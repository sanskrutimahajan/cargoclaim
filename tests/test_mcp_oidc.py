"""MCP server in oidc mode: RS256 access tokens from an OpenID Connect provider (Keycloak), keys from JWKS.
The provider is replaced by locally generated RSA keys, so these tests run offline. The live flow against Keycloak
(discovery, dynamic client registration, authorization code + PKCE) is scripted in ops/oauth_demo.py."""
import base64, hashlib, hmac, json, sys, time
from pathlib import Path

import anyio, jwt, pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config, mcp_auth  # noqa: E402

ISSUER = "https://idp.test/realms/cargoclaim"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)       # same kid, different provider


class FakeJWKS:
    """Stands in for jwt.PyJWKClient: one published RSA key with kid 'k1'."""
    class Key:
        key_type, algorithm_name = "RSA", "RS256"
        def __init__(self, key): self.key = key
    def __init__(self, fail=False): self.fail = fail
    def get_signing_key_from_jwt(self, token):
        if jwt.get_unverified_header(token).get("kid") != "k1": raise jwt.PyJWKClientError("unknown kid")
        return self.Key(KEY.public_key())
    def get_signing_keys(self):
        if self.fail: raise jwt.PyJWKClientConnectionError("provider down")
        return [self.Key(KEY.public_key())]


@pytest.fixture(autouse=True)
def oidc(monkeypatch):
    monkeypatch.setattr(config, "MCP_AUTH", "oidc")
    monkeypatch.setattr(config, "MCP_OIDC_ISSUER", ISSUER)
    monkeypatch.setattr(mcp_auth, "_jwks", FakeJWKS())


def claims(**over):
    now = int(time.time())
    c = {"iss": ISSUER, "aud": mcp_auth.resource_url(), "sub": "u-123", "azp": "claude-code-client",
         "preferred_username": "integration1", "realm_access": {"roles": ["integration", "offline_access"]},
         "scope": "kb:read claims:check audit:read", "iat": now, "exp": now + 300}
    c.update(over)
    return c

def sign(c, key=KEY, kid="k1"): return jwt.encode(c, key, algorithm="RS256", headers={"kid": kid})


def test_valid_provider_token_maps_role_to_scopes():
    t = mcp_auth.verify_oidc(sign(claims()))
    assert t.subject == "u-123" and t.client_id == "claude-code-client"
    assert t.scopes == ["kb:read", "claims:check"]                     # audit:read asked for, but not in the role
    assert t.claims["role"] == "integration" and t.claims["username"] == "integration1"

def test_strongest_known_role_wins_and_unknown_roles_get_nothing():
    assert mcp_auth.verify_oidc(sign(claims(realm_access={"roles": ["viewer", "coordinator"]}))).claims["role"] == "coordinator"
    assert mcp_auth.verify_oidc(sign(claims(realm_access={"roles": ["offline_access"]}))) is None
    assert mcp_auth.verify_oidc(sign(claims(realm_access=None))) is None

def test_scopes_are_capped_by_what_the_token_carries():
    t = mcp_auth.verify_oidc(sign(claims(realm_access={"roles": ["coordinator"]}, scope="kb:read")))
    assert t.scopes == ["kb:read"]

@pytest.mark.parametrize("bad", [
    {"aud": "claude-code-client"},                 # an ID token: issued for the client, not for this server
    {"iss": "https://evil.test/realms/cargoclaim"},
    {"iat": int(time.time()) - 900, "exp": int(time.time()) - 600},
    {"exp": int(time.time()) + 3 * 86400},          # lifetime over a day
])
def test_wrong_audience_issuer_or_lifetime_is_refused(bad):
    assert mcp_auth.verify_oidc(sign(claims(**bad))) is None

def test_key_from_another_provider_or_unknown_kid_is_refused():
    assert mcp_auth.verify_oidc(sign(claims(), key=OTHER)) is None
    assert mcp_auth.verify_oidc(sign(claims(), kid="k9")) is None

def test_algorithm_confusion_is_refused():
    """HS256 'signed' with the provider's public key: works against verifiers that trust the token's alg header."""
    pem = KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=")
    head_body = b64({"alg": "HS256", "typ": "JWT", "kid": "k1"}) + b"." + b64(claims())
    forged = head_body + b"." + base64.urlsafe_b64encode(hmac.new(pem, head_body, hashlib.sha256).digest()).rstrip(b"=")
    assert mcp_auth.verify_oidc(forged.decode()) is None
    assert mcp_auth.verify_oidc(jwt.encode(claims(), None, algorithm="none")) is None

def test_local_tokens_are_not_accepted_in_oidc_mode(monkeypatch):
    monkeypatch.setenv("CARGOCLAIM_MCP_JWT_SECRET", "s" * 40)
    local = mcp_auth.issue("x", "coordinator")
    assert anyio.run(mcp_auth.JWTVerifier().verify_token, local) is None
    assert anyio.run(mcp_auth.JWTVerifier().verify_token, sign(claims())).subject == "u-123"

def test_server_fails_closed_without_provider_keys(monkeypatch):
    mcp_auth.check_ready()
    monkeypatch.setattr(mcp_auth, "_jwks", FakeJWKS(fail=True))
    with pytest.raises(mcp_auth.AuthError): mcp_auth.check_ready()
    monkeypatch.setattr(config, "MCP_AUTH", "basic")
    with pytest.raises(mcp_auth.AuthError): mcp_auth.check_ready()

def test_metadata_points_clients_to_the_provider():
    assert mcp_auth.authorization_server() == ISSUER

def test_realm_file_matches_the_server():
    realm = json.loads((Path(__file__).resolve().parent.parent / "deploy" / "keycloak" / "cargoclaim-realm.json").read_text())
    assert {r["name"] for r in realm["roles"]["realm"]} == set(mcp_auth.ROLES)
    scope = next(s for s in realm["clientScopes"] if s["name"] == "cargoclaim-mcp")
    aud = next(m for m in scope["protocolMappers"] if m["protocolMapper"] == "oidc-audience-mapper")
    assert aud["config"]["included.custom.audience"] == "http://127.0.0.1:8100/mcp"
    assert {s for r in mcp_auth.ROLES.values() for s in r} <= {s["name"] for s in realm["clientScopes"]}
    cli = next(c for c in realm["clients"] if c["clientId"] == "cargoclaim-cli")
    assert cli["publicClient"] and cli["attributes"]["pkce.code.challenge.method"] == "S256" and not cli["directAccessGrantsEnabled"]
    assert realm["accessTokenLifespan"] <= 300 and realm["revokeRefreshToken"]
