"""Walk the full MCP authorization flow against the local Keycloak, the way an MCP client does, then call the server.

  1. Call the MCP server with no token: 401 with a pointer to its protected-resource metadata (RFC 9728).
  2. Read the metadata, then the authorization server's OpenID configuration.
  3. Register a client dynamically (RFC 7591), or use the pre-registered `cargoclaim-cli` client.
  4. Sign in with authorization code + PKCE (S256): the login form (and consent screen, if shown) is submitted here
     with the demo user's password, as a browser would.
  5. Exchange the code for an RS256 access token and call MCP tools with it.

Run (docker compose up keycloak, and the MCP server with CARGOCLAIM_MCP_AUTH=oidc):
  python ops/oauth_demo.py --user integration1 --register
Demo users (local realm only): viewer1, integration1, coordinator1; password = <user without digit>-demo-pass.
"""
import argparse, base64, getpass, hashlib, html, json, re, secrets, sys
from urllib.parse import parse_qs, urljoin, urlparse

import requests

REDIRECT = "http://127.0.0.1:8765/callback"          # never contacted: the code is read from the redirect itself


def _b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def discover(mcp_url):
    r = requests.post(mcp_url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                      headers={"Accept": "application/json, text/event-stream"}, timeout=10)
    assert r.status_code == 401, f"expected 401 without a token, got {r.status_code}"
    meta_url = re.search(r'resource_metadata="([^"]+)"', r.headers.get("WWW-Authenticate", "")).group(1)
    meta = requests.get(meta_url, timeout=10).json()
    issuer = meta["authorization_servers"][0].rstrip("/")
    oidc = requests.get(issuer + "/.well-known/openid-configuration", timeout=10).json()
    print(f"1-2. 401 without a token; resource {meta['resource']} is protected by {issuer}")
    return meta, oidc


def register(oidc):
    body = {"client_name": "CargoClaim OAuth demo", "redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}
    r = requests.post(oidc["registration_endpoint"], json=body, timeout=10)
    r.raise_for_status()
    cid = r.json()["client_id"]
    print(f"3. registered client dynamically: {cid}")
    return cid


def _form(page):
    """The first form on a Keycloak page: its action and hidden inputs."""
    action = html.unescape(re.search(r'<form[^>]+action="([^"]+)"', page).group(1))
    hidden = dict(re.findall(r'<input[^>]+type="hidden"[^>]+name="([^"]+)"[^>]+value="([^"]*)"', page))
    return action, hidden


def login(oidc, client_id, resource, user, password):
    verifier = _b64(secrets.token_bytes(32))
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    state = _b64(secrets.token_bytes(12))
    s = requests.Session()
    local = urlparse(oidc["authorization_endpoint"]).hostname in ("localhost", "127.0.0.1")

    def browser_cookies():                       # browsers send Secure cookies to http://localhost; requests does not
        if local:
            for c in s.cookies: c.secure = False
    r = s.get(oidc["authorization_endpoint"], params={
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "scope": "openid",
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state, "resource": resource}, timeout=10)
    r.raise_for_status()
    browser_cookies()
    action, _ = _form(r.text)
    r = s.post(action, data={"username": user, "password": password, "credentialId": ""}, allow_redirects=False, timeout=10)
    for _ in range(6):                                                # consent screen for dynamically registered clients
        if r.status_code in (301, 302, 303) and r.headers["Location"].startswith(REDIRECT): break
        if r.status_code in (301, 302, 303):                          # another Keycloak page (for example consent)
            browser_cookies()
            r = s.get(urljoin(r.url, r.headers["Location"]), allow_redirects=False, timeout=10)
            continue
        if r.status_code == 200 and 'name="accept"' in r.text:
            browser_cookies()
            action, hidden = _form(r.text)
            r = s.post(urljoin(r.url, action), data={**hidden, "accept": "Yes"}, allow_redirects=False, timeout=10)
            print("   consent screen accepted")
            continue
        sys.exit(f"sign in failed (HTTP {r.status_code}); check the user name and password")
    q = parse_qs(urlparse(r.headers["Location"]).query)
    assert q.get("state") == [state], "state mismatch"
    print(f"4. signed in as {user} with authorization code + PKCE (S256)")
    t = requests.post(oidc["token_endpoint"], data={"grant_type": "authorization_code", "code": q["code"][0],
                      "redirect_uri": REDIRECT, "client_id": client_id, "code_verifier": verifier}, timeout=10)
    t.raise_for_status()
    return t.json()["access_token"]


def show_token(token):
    head, payload = (json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4))) for p in token.split(".")[:2])
    print(f"5. access token: alg={head['alg']} kid={head.get('kid', '')[:8]}... aud={payload.get('aud')} "
          f"roles={payload.get('realm_access', {}).get('roles')} expires in {payload['exp'] - payload['iat']} s")


def call_mcp(mcp_url, token):
    import anyio, httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def go():
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as hc, \
                streamable_http_client(mcp_url, http_client=hc) as (r, w, _), ClientSession(r, w) as s:
            await s.initialize()
            print(f"   tools: {len((await s.list_tools()).tools)}")
            for name, args in [("get_insurer_checklist", {"insurer_id": "bluewater_mutual"}),
                               ("run_claim_check", {"document_text": "--- Bill of Lading (BOL-1) ---\nShipment ID: BL-1. "
                                                    "Shipper: Acme Exports. Consignee: Harbor Supply Co.\n"
                                                    "Goods: 10 cartons, tiles. Ship date: 2 March 2026."}),
                               ("list_all_checks", {"limit": 3}), ("list_my_checks", {"limit": 3})]:
                res = await s.call_tool(name, args)
                text = res.content[0].text if res.content else ""
                print(f"   {name}: {'DENIED ' + text if res.isError else 'ok'}")
    anyio.run(go)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--mcp", default="http://127.0.0.1:8100/mcp")
    p.add_argument("--user", default="integration1")
    p.add_argument("--password", help="defaults to the demo password for the demo users")
    p.add_argument("--register", action="store_true", help="register a new client dynamically instead of cargoclaim-cli")
    a = p.parse_args()
    password = a.password or (f"{a.user.rstrip('0123456789')}-demo-pass" if a.user[:-1] in ("viewer", "integration", "coordinator")
                              else getpass.getpass(f"Password for {a.user}: "))
    meta, oidc = discover(a.mcp)
    client_id = register(oidc) if a.register else "cargoclaim-cli"
    token = login(oidc, client_id, meta["resource"], a.user, password)
    show_token(token)
    call_mcp(a.mcp, token)


if __name__ == "__main__":
    main()
