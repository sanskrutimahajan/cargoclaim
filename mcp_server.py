"""MCP servers for CargoClaim.

1. `mcp` (module level): the claim workflow for MCP clients, over two transports.
     python mcp_server.py           stdio, for a local client (Claude Desktop, MCP Inspector). Identity: local-stdio.
     python mcp_server.py --http    streamable HTTP on CARGOCLAIM_MCP_HOST:CARGOCLAIM_MCP_PORT (default 127.0.0.1:8100),
                                    path /mcp. Every request needs a bearer token (mcp_auth.py); without
                                    CARGOCLAIM_MCP_JWT_SECRET the server refuses to start.
   Every tool and resource checks the caller's scope, is rate limited per caller and writes an audit record
   (who, which tool, result; never document text). Tools declare output schemas, so clients get typed results.
   Resources: insurer checklists and guidance clauses, readable by URI.
2. `desk_server(desk)`: the claims desk for the desk assistant (assistant.py), which is an MCP client. It finds these
   tools with tools/list and runs them with tools/call. The server is built per question over that session's desk
   snapshot and connected in memory, so no claim data leaves the process and no extra service is deployed.
Every tool on both servers is read-only and says so with the MCP readOnlyHint annotation.
"""
import argparse, functools, time
from typing import Literal, Optional

from typing_extensions import TypedDict              # pydantic needs this TypedDict on Python < 3.12

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

import audit, config, graph, mcp_auth, security, tools

MAX_K = 10
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
LIMITER = mcp_auth.RateLimiter()


def _transport_security():
    if not config.MCP_ALLOWED_HOSTS: return None          # SDK default: DNS rebinding protection for localhost
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=config.MCP_ALLOWED_HOSTS,
                                     allowed_origins=[])


mcp = FastMCP(
    "cargoclaim",
    instructions="CargoClaim checks cargo damage claim documents against an insurer's checklist. It never decides "
                 "fault, coverage or payment. All tools are read-only.",
    token_verifier=mcp_auth.JWTVerifier(),
    auth=AuthSettings(issuer_url=mcp_auth.authorization_server(), resource_server_url=mcp_auth.resource_url(),
                      required_scopes=["kb:read"], validate_token_resource=True),
    host=config.MCP_HOST, port=config.MCP_PORT, max_request_body_size=config.MAX_BODY_BYTES,
    transport_security=_transport_security(),
)


# ---------------------------------------------------------------- caller identity, scope, rate limit, audit
def caller():
    """Who is calling: the verified bearer token over HTTP, else the local stdio identity."""
    t = get_access_token()
    if t is None: return dict(mcp_auth.LOCAL)
    c = t.claims or {}
    return {"sub": t.subject or t.client_id, "role": c.get("role", "unknown"), "scopes": tuple(t.scopes),
            "username": c.get("username"), "client": c.get("client")}


def _audit(name, who, result, raw_text=""):
    extra = {k: who[k] for k in ("username", "client") if who.get(k)}       # who signed in, through which OAuth client
    audit.log_action(f"mcp_{name}", raw_text, who["sub"], who["role"], doc_id="-", tool=name, result=result, **extra)


def guarded(scope, audits_itself=False):
    """Scope check, then rate limit, then the call; every outcome is audited. Errors reach the client as isError."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            who, name, raw = caller(), fn.__name__, kwargs.get("document_text", "")
            if scope not in who["scopes"]:
                _audit(name, who, "denied_scope", raw)
                raise PermissionError(f"forbidden: this tool needs the '{scope}' scope")
            wait = LIMITER.check(who["sub"])
            if wait:
                _audit(name, who, "rate_limited", raw)
                raise RuntimeError(f"rate limited: retry in {wait} s")
            try: out = fn(*args, **kwargs)
            except Exception:
                _audit(name, who, "error", raw); raise
            if not audits_itself: _audit(name, who, "ok", raw)
            return out
        return inner
    return wrap


# ---------------------------------------------------------------- output schemas (clients get typed results)
class Checklist(TypedDict, total=False):
    insurer_id: str
    insurer_name: str
    version: str
    requirements: list[dict]

class GuidanceHit(TypedDict, total=False):
    id: str
    topic: str
    title: str
    text: str
    score: float

class ChecklistItem(TypedDict, total=False):
    requirement_id: str
    item: str
    requirement: str
    status: Literal["present", "missing", "incomplete"]
    source_document: Optional[str]
    missing_fields: list[str]
    note: str

class Consistency(TypedDict):
    findings: list[dict]
    quantity_reconciliation: Optional[dict]

class TimelineEvent(TypedDict, total=False):
    date: str
    event: str
    status: str
    confidence: str
    source_document: str

class ClaimCheck(TypedDict, total=False):
    """Steps that did not run (for example when the run stops to ask about a mismatched document) are null."""
    outcome: str
    completeness: Optional[list[ChecklistItem]]
    findings: Optional[list[dict]]
    timeline: Optional[list[TimelineEvent]]
    questions: Optional[list[dict]]
    packet: Optional[dict]
    security_notices: Optional[list[dict]]

class AuditRecord(TypedDict, total=False):
    ts: str
    actor: str
    username: str
    client: str
    role: str
    action: str
    result: str
    outcome: str
    insurer: str


def _docs(text):
    err = security.check_size(security.normalize(text))
    if err: raise ValueError(err)                       # FastMCP returns this to the client as isError: true
    d = tools.parse_documents(text)
    for x in d: x["fields"] = tools.extract_fields(x)
    return d


def _safe(r): return {k: r[k] for k in AuditRecord.__annotations__ if k in r}


# ---------------------------------------------------------------- tools
@mcp.tool(annotations=READ_ONLY)
@guarded("kb:read")
def get_insurer_checklist(insurer_id: str = "atlas_marine") -> Checklist:
    """Return one insurer's required-document checklist (exact lookup, read-only).
    Use when you need the list of documents an insurer requires and its notice-of-loss window.
    Input: insurer_id, one of atlas_marine, bluewater_mutual, keel_compass. Unknown IDs return an error. No side effects."""
    return tools.retrieve_checklist(insurer_id)

@mcp.tool(annotations=READ_ONLY)
@guarded("kb:read")
def search_claim_guidance(query: str, topic: str = "", k: int = 3) -> list[GuidanceHit]:
    """Search the synthetic claim-documentation guidance (TF-IDF ranking, read-only).
    Use to explain WHY a document or check matters. Do not use it to decide fault, coverage or payment: the KB does not cover that.
    Inputs: query (free text); topic (optional filter, e.g. damage_report, quantity, date); k = 1-10 results (clamped). No side effects."""
    return tools.retrieve(query, k=max(1, min(int(k), MAX_K)), topic=topic or None)

@mcp.tool(annotations=READ_ONLY)
@guarded("claims:check")
def check_completeness(document_text: str, insurer_id: str = "atlas_marine") -> list[ChecklistItem]:
    """Mark each checklist item present / missing / incomplete for a bundle (read-only).
    Input: document_text, documents separated by '--- Type (ID) ---' title lines (max 200,000 characters, 40 documents); insurer_id.
    Use run_claim_check instead when you need the whole review. No side effects."""
    return tools.check_completeness(_docs(document_text), tools.retrieve_checklist(insurer_id))

@mcp.tool(annotations=READ_ONLY)
@guarded("claims:check")
def check_consistency(document_text: str) -> Consistency:
    """Reconcile carton counts (shipped = good + damaged + lost), compare duplicate documents and date order (read-only).
    Input: document_text in the same format as check_completeness. Returns conflicts with both source documents. No side effects."""
    f, r = tools.check_consistency(_docs(document_text)); return {"findings": f, "quantity_reconciliation": r}

@mcp.tool(annotations=READ_ONLY)
@guarded("claims:check")
def build_timeline(document_text: str) -> list[TimelineEvent]:
    """Build a dated, source-linked timeline; formal documents are 'confirmed', emails 'unverified' (read-only).
    Input: document_text in the same format as check_completeness. No side effects."""
    return tools.build_timeline(_docs(document_text))

@mcp.tool(annotations=READ_ONLY)
@guarded("claims:check", audits_itself=True)
def run_claim_check(document_text: str, insurer_id: str = "atlas_marine") -> ClaimCheck:
    """Run the full review: validation, shipment match, checklist, consistency, timeline, questions and packet (read-only).
    Use this for a complete answer. It stops and asks if a document belongs to another shipment.
    Never returns the coordinator's memory profile. Input limits as in check_completeness. No side effects."""
    who, t = caller(), time.perf_counter()
    o = graph.run(document_text, insurer_id, profile={})       # profile={}: MCP clients never read the coordinator's memory
    audit.log_run(o, document_text, insurer_id, actor=who["sub"], role=who["role"],
                  latency_ms=(time.perf_counter() - t) * 1000, action="mcp_run_claim_check")
    return {k: o.get(k) for k in ("outcome", "completeness", "findings", "timeline", "questions", "packet", "security_notices")}

@mcp.tool(annotations=READ_ONLY)
@guarded("claims:check")
def list_my_checks(limit: int = 20) -> list[AuditRecord]:
    """Your own recent MCP calls from the audit log: time, tool, result (read-only). Never shows other callers' records
    and never holds document text. limit = 1-100. No side effects."""
    return [_safe(r) for r in audit.read_records("mcp_", actor=caller()["sub"], limit=max(1, min(int(limit), 100)))]

@mcp.tool(annotations=READ_ONLY)
@guarded("audit:read")
def list_all_checks(limit: int = 50, actor: str = "") -> list[AuditRecord]:
    """Every caller's recent MCP calls (coordinator only; needs the audit:read scope). Optionally filter by actor.
    Never holds document text. limit = 1-200. No side effects."""
    return [_safe(r) for r in audit.read_records("mcp_", actor=actor or None, limit=max(1, min(int(limit), 200)))]


# ---------------------------------------------------------------- resources (readable by URI)
@mcp.resource("cargoclaim://insurers", mime_type="application/json")
@guarded("kb:read")
def insurers() -> list[dict]:
    """The insurers CargoClaim has checklists for (synthetic)."""
    return [{"insurer_id": i, "insurer_name": tools.load_checklist(i)["insurer_name"],
             "checklist_uri": f"cargoclaim://insurers/{i}/checklist"} for i in sorted(tools.CHECKLISTS)]

@mcp.resource("cargoclaim://insurers/{insurer_id}/checklist", mime_type="application/json")
@guarded("kb:read")
def insurer_checklist(insurer_id: str) -> dict:
    """One insurer's required-document checklist."""
    return tools.retrieve_checklist(insurer_id)

@mcp.resource("cargoclaim://guidance", mime_type="application/json")
@guarded("kb:read")
def guidance_index() -> list[dict]:
    """Index of the guidance clauses (id, topic, title)."""
    return [{"id": c["id"], "topic": c["topic"], "title": c["title"], "uri": f"cargoclaim://guidance/{c['id']}"}
            for c in tools.load_kb()]

@mcp.resource("cargoclaim://guidance/{clause_id}", mime_type="application/json")
@guarded("kb:read")
def guidance_clause(clause_id: str) -> dict:
    """One guidance clause in full."""
    c = next((c for c in tools.load_kb() if c["id"] == clause_id), None)
    if c is None: raise ValueError(f"no guidance clause '{clause_id}'")
    return c


# ---------------------------------------------------------------- desk server (for the desk assistant)
DeskStatus = Literal["any", "Waiting on customer", "Needs review", "On hold", "Ready to file"]


def desk_server(desk):
    """An MCP server over one desk snapshot (a list of claim dicts with no document text), for the desk assistant."""
    import assistant
    srv = FastMCP("cargoclaim-desk")

    @srv.tool(annotations=READ_ONLY)
    def find_claims(query: str) -> dict:
        """Find claims on the desk by shipment number, claim id, shipper, consignee or goods.
        Returns a short summary of each match. Use an empty query to list every claim."""
        return assistant.find_claims(desk, query)

    @srv.tool(annotations=READ_ONLY)
    def get_claim_details(claim: str) -> dict:
        """Full status of one claim: missing and incomplete documents, mismatches, the open requests to the
        customer, the notice of loss deadline and what to do next. Takes the claim id from find_claims."""
        return assistant.get_claim_details(desk, claim)

    @srv.tool(annotations=READ_ONLY)
    def list_claims(status: DeskStatus = "any", due_within_days: Optional[int] = None) -> dict:
        """List claims, optionally only those with a given status and/or whose notice of loss is due within
        a number of days. Sorted by deadline, soonest first."""
        return assistant.list_claims(desk, status, due_within_days)

    return srv


def main(argv=None):
    p = argparse.ArgumentParser(description="CargoClaim MCP server")
    p.add_argument("--http", action="store_true", help="serve streamable HTTP with bearer-token auth instead of stdio")
    a = p.parse_args(argv)
    if a.http:
        mcp_auth.check_ready()                            # fail closed: no secret or no provider keys, no HTTP server
        mcp.run(transport="streamable-http")
    else:
        mcp.run()


if __name__ == "__main__":
    main()
