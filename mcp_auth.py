"""Authentication, permissions and rate limiting for the CargoClaim MCP server over HTTP.

JWT bearer auth with role based scopes, following the resource server side of the MCP authorization spec (this is not a
full OAuth 2.1 deployment: there is no authorization server, login or consent). Every HTTP request must carry
`Authorization: Bearer <token>`, and the server publishes protected-resource metadata (RFC 9728) so clients know how
to authenticate. Tokens are JWTs signed with HS256 by CargoClaim's own small issuer (this module's CLI). There is no
login page or third-party identity provider; an operator issues a token per client.

Roles and scopes (a token carries one role; its scopes are the role's scopes, never more):
  viewer       kb:read                          read insurer checklists and guidance only
  integration  kb:read claims:check              also run checks; sees only its own audit records
  coordinator  kb:read claims:check audit:read   also reads every MCP caller's audit records

Issue a token:  CARGOCLAIM_MCP_JWT_SECRET=... python mcp_auth.py issue --sub acme-tms --role integration --ttl 3600
"""
import argparse, os, threading, time, uuid
from collections import deque

import jwt
from mcp.server.auth.provider import AccessToken

import config

ROLES = {
    "viewer": ("kb:read",),
    "integration": ("kb:read", "claims:check"),
    "coordinator": ("kb:read", "claims:check", "audit:read"),
}
ALGORITHM = "HS256"                     # pinned: tokens signed with any other algorithm (including "none") are refused
MAX_TTL_S = 24 * 3600                   # a token lives at most a day
MIN_SECRET_BYTES = 32
ISSUER = "cargoclaim-mcp"


class AuthError(Exception):
    pass


def secret():
    s = os.environ.get("CARGOCLAIM_MCP_JWT_SECRET", "")
    if len(s.encode()) < MIN_SECRET_BYTES:
        raise AuthError(f"CARGOCLAIM_MCP_JWT_SECRET must be set to at least {MIN_SECRET_BYTES} bytes")
    return s


def resource_url():
    """The audience every token is issued for: this server's MCP endpoint."""
    return config.MCP_PUBLIC_URL.rstrip("/") + "/mcp"


def issue(sub, role, ttl_s=3600, now=None):
    if role not in ROLES: raise AuthError(f"unknown role '{role}'; one of {sorted(ROLES)}")
    if not sub or len(sub) > 64: raise AuthError("sub must be 1 to 64 characters")
    ttl_s = int(ttl_s)
    if not 0 < ttl_s <= MAX_TTL_S: raise AuthError(f"ttl must be between 1 and {MAX_TTL_S} seconds")
    now = int(now if now is not None else time.time())
    claims = {"iss": ISSUER, "aud": resource_url(), "sub": sub, "role": role, "scope": " ".join(ROLES[role]),
              "iat": now, "exp": now + ttl_s, "jti": uuid.uuid4().hex}
    return jwt.encode(claims, secret(), algorithm=ALGORITHM)


def verify(token):
    """Return an AccessToken, or None for any invalid token (bad signature, expired, wrong issuer or audience,
    unknown role, lifetime over a day). Scopes come from the role table, so a token cannot grant itself more."""
    try:
        c = jwt.decode(token, secret(), algorithms=[ALGORITHM], audience=resource_url(), issuer=ISSUER,
                       options={"require": ["exp", "iat", "sub", "aud", "iss"]}, leeway=30)
    except (jwt.PyJWTError, AuthError):
        return None
    role = c.get("role")
    if role not in ROLES or c["exp"] - c["iat"] > MAX_TTL_S: return None
    asked = set(str(c.get("scope", "")).split())
    scopes = [s for s in ROLES[role] if s in asked]
    return AccessToken(token=token, client_id=c["sub"], subject=c["sub"], scopes=scopes, expires_at=int(c["exp"]),
                       resource=resource_url(), claims={"role": role, "jti": c.get("jti")})


class JWTVerifier:
    """The MCP SDK's TokenVerifier protocol."""
    async def verify_token(self, token):
        return verify(token)


# Identity of a local stdio client: the trust boundary is the operating-system user who started the process, so it
# gets the integration role (it can run checks) but never audit:read.
LOCAL = {"sub": "local-stdio", "role": "integration", "scopes": ROLES["integration"]}


class RateLimiter:
    """Sliding one-minute window per caller, the same rule as the REST API."""
    def __init__(self, per_min=None):
        self.per_min, self._hits, self._lock = per_min, {}, threading.Lock()

    def check(self, caller):
        """0 if allowed, else the seconds to wait."""
        limit = self.per_min if self.per_min is not None else config.MCP_RATE_LIMIT_PER_MIN
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(caller, deque())
            while q and now - q[0] > 60: q.popleft()
            if len(q) >= limit: return max(1, int(60 - (now - q[0])))
            q.append(now)
        return 0


def _cli():
    p = argparse.ArgumentParser(description="Issue a CargoClaim MCP access token")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("issue")
    i.add_argument("--sub", required=True, help="client name, e.g. acme-tms")
    i.add_argument("--role", required=True, choices=sorted(ROLES))
    i.add_argument("--ttl", type=int, default=3600, help="seconds, at most 86400")
    a = p.parse_args()
    try: print(issue(a.sub, a.role, a.ttl))
    except AuthError as e: p.error(str(e))


if __name__ == "__main__":
    _cli()
