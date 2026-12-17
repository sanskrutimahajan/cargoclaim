"""Authentication, permissions and rate limiting for the CargoClaim MCP server over HTTP.

The MCP server is an OAuth 2.1 protected resource (MCP authorization spec). Every HTTP request must carry
`Authorization: Bearer <access token>`; a missing or bad token gets 401 pointing to the protected-resource metadata
(RFC 9728), which names the authorization server. Two modes (CARGOCLAIM_MCP_AUTH):

  oidc   The authorization server is a real OpenID Connect provider: Keycloak in docker-compose (realm in
         deploy/keycloak/). Users sign in there (authorization code + PKCE, optional dynamic client registration), and
         Keycloak signs short-lived RS256 access tokens. The server fetches the public keys from the provider's JWKS
         endpoint (so keys rotate without a restart), pins RS256 and checks issuer, audience (this server) and expiry.
         Revocation: access tokens live 5 minutes and refresh tokens are revoked in Keycloak.
  local  For tests and offline use: HS256 tokens from this module's CLI (no login flow).

Roles and scopes (the role comes from the token; its scopes are the role's scopes, never more):
  viewer       kb:read                          read insurer checklists and guidance only
  integration  kb:read claims:check              also run checks; sees only its own audit records
  coordinator  kb:read claims:check audit:read   also reads every MCP caller's audit records

Local mode token:  CARGOCLAIM_MCP_JWT_SECRET=... python mcp_auth.py issue --sub acme-tms --role integration --ttl 3600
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
ALGORITHM = "HS256"                     # local mode, pinned: any other algorithm (including "none") is refused
OIDC_ALGORITHM = "RS256"                # oidc mode, pinned: an HS256 token "signed" with the public key is refused
RANK = ("coordinator", "integration", "viewer")     # a user with several roles acts with the strongest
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


_jwks = None

def _jwk_client():
    global _jwks
    if _jwks is None:
        _jwks = jwt.PyJWKClient(config.MCP_OIDC_JWKS_URL, cache_keys=True, lifespan=300, timeout=5)
    return _jwks


def verify_oidc(token):
    """Validate an access token from the OpenID Connect provider. None for anything invalid: unknown signing key,
    wrong algorithm, wrong issuer or audience (an ID token is for the client, not this server), expired, no known role."""
    try:
        key = _jwk_client().get_signing_key_from_jwt(token).key
        c = jwt.decode(token, key, algorithms=[OIDC_ALGORITHM], audience=resource_url(), issuer=config.MCP_OIDC_ISSUER,
                       options={"require": ["exp", "iat", "sub", "aud", "iss"]}, leeway=30)
    except (jwt.PyJWTError, OSError, ValueError):
        return None
    roles = set((c.get("realm_access") or {}).get("roles") or [])
    role = next((r for r in RANK if r in roles), None)
    if role is None or c["exp"] - c["iat"] > MAX_TTL_S: return None
    asked = set(str(c.get("scope", "")).split())
    scopes = [s for s in ROLES[role] if s in asked]
    return AccessToken(token=token, client_id=c.get("azp") or c["sub"], subject=c["sub"], scopes=scopes,
                       expires_at=int(c["exp"]), resource=resource_url(),
                       claims={"role": role, "username": c.get("preferred_username"), "client": c.get("azp"), "jti": c.get("jti")})


def authorization_server():
    """Where clients sign in, as published in the protected-resource metadata."""
    return config.MCP_OIDC_ISSUER if config.MCP_AUTH == "oidc" else config.MCP_PUBLIC_URL


def check_ready():
    """Fail closed before serving HTTP: local mode needs the signing secret, oidc mode needs the provider's keys."""
    if config.MCP_AUTH == "oidc":
        try: keys = _jwk_client().get_signing_keys()
        except Exception as e: raise AuthError(f"cannot load signing keys from {config.MCP_OIDC_JWKS_URL}: {type(e).__name__}")
        if not any(getattr(k, "algorithm_name", None) == OIDC_ALGORITHM or k.key_type == "RSA" for k in keys):
            raise AuthError("the provider publishes no RSA signing key")
    elif config.MCP_AUTH == "local":
        secret()
    else:
        raise AuthError(f"CARGOCLAIM_MCP_AUTH must be 'oidc' or 'local', not '{config.MCP_AUTH}'")


class JWTVerifier:
    """The MCP SDK's TokenVerifier protocol. The JWKS lookup may do network I/O, so it runs in a worker thread."""
    async def verify_token(self, token):
        if config.MCP_AUTH == "oidc":
            import anyio
            return await anyio.to_thread.run_sync(verify_oidc, token)
        return verify(token) if config.MCP_AUTH == "local" else None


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
