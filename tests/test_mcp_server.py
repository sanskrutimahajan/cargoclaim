"""MCP server: tokens, scopes, per-caller isolation, rate limit, audit, output schemas and resources.
The HTTP tests start the real streamable HTTP server (uvicorn) and call it as an outside client would."""
import json, os, socket, subprocess, sys, threading, time
from pathlib import Path

import anyio, httpx, jwt, pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import audit, mcp_auth, mcp_server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = (ROOT / "data" / "samples" / "bl4471_complete.txt").read_text()
SECRET = "test-secret-" + "x" * 40


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("CARGOCLAIM_MCP_JWT_SECRET", SECRET)
        mp.setattr(audit, "LOG", tmp_path_factory.mktemp("audit") / "audit.jsonl")
        yield mp


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    monkeypatch.setattr(mcp_server, "LIMITER", mcp_auth.RateLimiter(per_min=1000))


# ---------------------------------------------------------------- tokens
def test_token_round_trip_gives_the_roles_scopes(env):
    t = mcp_auth.verify(mcp_auth.issue("acme-tms", "integration"))
    assert t.subject == "acme-tms" and t.scopes == ["kb:read", "claims:check"] and t.claims["role"] == "integration"

def test_bad_tokens_are_refused(env):
    now = int(time.time())
    good = {"iss": mcp_auth.ISSUER, "aud": mcp_auth.resource_url(), "sub": "x", "role": "coordinator",
            "scope": "kb:read claims:check audit:read", "iat": now, "exp": now + 600}
    sign = lambda c, key=SECRET, alg="HS256": jwt.encode(c, key, algorithm=alg)
    assert mcp_auth.verify(sign(good)) is not None
    assert mcp_auth.verify(sign(good, key="another-secret-" + "y" * 40)) is None          # wrong signature
    assert mcp_auth.verify(sign({**good, "iat": now - 7200, "exp": now - 3600})) is None  # expired
    assert mcp_auth.verify(sign({**good, "aud": "http://evil.example/mcp"})) is None      # issued for another server
    assert mcp_auth.verify(sign({**good, "iss": "someone-else"})) is None
    assert mcp_auth.verify(sign({**good, "role": "admin"})) is None                       # unknown role
    assert mcp_auth.verify(sign({**good, "exp": now + 3 * 86400})) is None                # lives longer than a day
    assert mcp_auth.verify(jwt.encode(good, None, algorithm="none")) is None             # unsigned
    assert mcp_auth.verify("not-a-token") is None

def test_a_token_cannot_grant_itself_more_than_its_role(env):
    now = int(time.time())
    forged = jwt.encode({"iss": mcp_auth.ISSUER, "aud": mcp_auth.resource_url(), "sub": "x", "role": "viewer",
                         "scope": "kb:read claims:check audit:read", "iat": now, "exp": now + 600}, SECRET, algorithm="HS256")
    assert mcp_auth.verify(forged).scopes == ["kb:read"]

def test_issuer_refuses_weak_secret_long_ttl_and_unknown_role(env, monkeypatch):
    with pytest.raises(mcp_auth.AuthError): mcp_auth.issue("x", "integration", ttl_s=3 * 86400)
    with pytest.raises(mcp_auth.AuthError): mcp_auth.issue("x", "root")
    monkeypatch.setenv("CARGOCLAIM_MCP_JWT_SECRET", "short")
    with pytest.raises(mcp_auth.AuthError): mcp_auth.issue("x", "integration")
    assert mcp_auth.verify("anything") is None

def test_http_server_will_not_start_without_a_secret(monkeypatch):
    monkeypatch.delenv("CARGOCLAIM_MCP_JWT_SECRET", raising=False)
    with pytest.raises(mcp_auth.AuthError): mcp_server.main(["--http"])


# ---------------------------------------------------------------- real HTTP transport
def _free_port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

@pytest.fixture(scope="module")
def http_url(env):
    import uvicorn
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(mcp_server.mcp.streamable_http_app(), host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=server.run, daemon=True); th.start()
    for _ in range(100):
        if server.started: break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True; th.join(5)

def _session(url, token, fn):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async def go():
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as hc, \
                streamable_http_client(url + "/mcp", http_client=hc) as (r, w, _), ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)
    return anyio.run(go)

def _call(url, token, name, args=None):
    async def fn(s): return await s.call_tool(name, args or {})
    return _session(url, token, fn)

def _data(res):
    assert not res.isError, res.content[0].text
    return res.structuredContent                       # typed result; list outputs come wrapped as {"result": [...]}

def test_http_without_or_with_a_bad_token_is_401_and_points_to_the_metadata(http_url):
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    hdr = {"Accept": "application/json, text/event-stream"}
    r = httpx.post(http_url + "/mcp", json=body, headers=hdr)
    assert r.status_code == 401 and "resource_metadata" in r.headers.get("www-authenticate", "")
    r = httpx.post(http_url + "/mcp", json=body, headers={**hdr, "Authorization": "Bearer forged.token.here"})
    assert r.status_code == 401
    meta = httpx.get(http_url + "/.well-known/oauth-protected-resource/mcp").json()
    assert meta["resource"] == mcp_auth.resource_url() and "kb:read" in meta["scopes_supported"]

def test_http_lists_typed_tools_and_resources(http_url, env):
    tok = mcp_auth.issue("viewer-1", "viewer")
    async def fn(s):
        return (await s.list_tools()).tools, (await s.list_resources()).resources, (await s.list_resource_templates()).resourceTemplates
    tl, rs, rt = _session(http_url, tok, fn)
    names = {t.name for t in tl}
    assert names == {"get_insurer_checklist", "search_claim_guidance", "check_completeness", "check_consistency",
                     "build_timeline", "run_claim_check", "list_my_checks", "list_all_checks"}
    assert all(t.outputSchema and t.annotations.readOnlyHint for t in tl)
    assert {str(r.uri) for r in rs} == {"cargoclaim://insurers", "cargoclaim://guidance"}
    assert {t.uriTemplate for t in rt} == {"cargoclaim://insurers/{insurer_id}/checklist", "cargoclaim://guidance/{clause_id}"}

def test_viewer_can_read_guidance_but_not_run_checks(http_url, env):
    tok = mcp_auth.issue("viewer-2", "viewer")
    res = _call(http_url, tok, "get_insurer_checklist", {"insurer_id": "bluewater_mutual"})
    assert res.structuredContent["insurer_id"] == "bluewater_mutual"                       # typed result
    denied = _call(http_url, tok, "run_claim_check", {"document_text": SAMPLE})
    assert denied.isError and "claims:check" in denied.content[0].text
    async def fn(s): return (await s.read_resource("cargoclaim://insurers/keel_compass/checklist")).contents[0].text
    assert json.loads(_session(http_url, tok, fn))["insurer_id"] == "keel_compass"
    rec = audit.read_records("mcp_run_claim_check", actor="viewer-2")
    assert rec and rec[0]["result"] == "denied_scope" and rec[0]["role"] == "viewer"

def test_callers_only_see_their_own_audit_records(http_url, env):
    a, b = mcp_auth.issue("tms-a", "integration"), mcp_auth.issue("tms-b", "integration")
    boss = mcp_auth.issue("coord-1", "coordinator")
    assert _data(_call(http_url, a, "run_claim_check", {"document_text": SAMPLE}))["outcome"]
    _data(_call(http_url, b, "get_insurer_checklist"))
    mine_a = _data(_call(http_url, a, "list_my_checks"))["result"]
    mine_b = _data(_call(http_url, b, "list_my_checks"))["result"]
    assert mine_a and {r["actor"] for r in mine_a} == {"tms-a"}
    assert mine_b and {r["actor"] for r in mine_b} == {"tms-b"}
    assert "mcp_run_claim_check" in {r["action"] for r in mine_a}
    assert _call(http_url, a, "list_all_checks").isError                                 # integration: no audit:read
    every = _data(_call(http_url, boss, "list_all_checks"))["result"]
    assert {"tms-a", "tms-b"} <= {r["actor"] for r in every}
    assert all("document_text" not in r and "input_sha256" not in r for r in every)

def test_claim_check_output_matches_its_schema_for_every_outcome(http_url, env):
    tok = mcp_auth.issue("tms-outcomes", "integration")
    for name, want in [("bl4471_complete", "packet_ready"), ("bl4471_wrong_shipment", "asked_user"),
                       ("bl4471_incomplete", None)]:
        res = _call(http_url, tok, "run_claim_check", {"document_text": (ROOT / "data" / "samples" / f"{name}.txt").read_text()})
        assert not res.isError, res.content[0].text
        assert res.structuredContent["outcome"] == want or want is None

def test_every_call_is_audited_with_the_caller(http_url, env):
    tok = mcp_auth.issue("tms-audit", "integration")
    _data(_call(http_url, tok, "build_timeline", {"document_text": SAMPLE}))
    r = audit.read_records("mcp_build_timeline", actor="tms-audit")[0]
    assert r["role"] == "integration" and r["result"] == "ok" and r["tool"] == "build_timeline"
    assert SAMPLE[:40] not in json.dumps(r)                                               # never document text

def test_rate_limit_is_per_caller(http_url, env, monkeypatch):
    monkeypatch.setattr(mcp_server, "LIMITER", mcp_auth.RateLimiter(per_min=2))
    a, b = mcp_auth.issue("burst-a", "viewer"), mcp_auth.issue("burst-b", "viewer")
    async def three(s): return [await s.call_tool("get_insurer_checklist", {}) for _ in range(3)]
    res = _session(http_url, a, three)
    assert [x.isError for x in res] == [False, False, True] and "rate limited" in res[2].content[0].text
    assert not _call(http_url, b, "get_insurer_checklist").isError                       # another caller is unaffected
    assert audit.read_records("mcp_get_insurer_checklist", actor="burst-a")[0]["result"] == "rate_limited"


# ---------------------------------------------------------------- stdio transport (local client)
def test_stdio_server_end_to_end(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    envv = {**os.environ, "CARGOCLAIM_DATA_DIR": str(tmp_path)}
    async def go():
        p = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server.py")], env=envv, cwd=str(ROOT))
        async with stdio_client(p) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            names = {t.name for t in (await s.list_tools()).tools}
            ok = await s.call_tool("list_my_checks", {})
            denied = await s.call_tool("list_all_checks", {})
            idx = json.loads((await s.read_resource("cargoclaim://guidance")).contents[0].text)
            return names, ok, denied, idx
    names, ok, denied, idx = anyio.run(go)
    assert len(names) == 8 and not ok.isError and denied.isError       # local identity: integration, no audit:read
    assert len(idx) == 11 and idx[0]["uri"].startswith("cargoclaim://guidance/")
