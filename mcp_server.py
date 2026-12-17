"""MCP servers for CargoClaim.

1. `mcp` (module level): the claim workflow for any MCP client (Claude Desktop, MCP Inspector, an agent).
   Run:  python mcp_server.py   (stdio transport)   |   test: npx @modelcontextprotocol/inspector python mcp_server.py
2. `desk_server(desk)`: the claims desk for the desk assistant (assistant.py), which is an MCP client. It finds these
   tools with tools/list and runs them with tools/call. The server is built per question over that session's desk
   snapshot and connected in memory, so no claim data leaves the process and no extra service is deployed.
Every tool on both servers is read-only and says so with the MCP readOnlyHint annotation.
"""
import time
from typing import Literal, Optional
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
import audit, graph, security, tools

mcp = FastMCP("cargoclaim")
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

MAX_K = 10

def _docs(text):
    err = security.check_size(security.normalize(text))
    if err: raise ValueError(err)                       # FastMCP returns this to the client as isError: true
    d = tools.parse_documents(text)
    for x in d: x["fields"] = tools.extract_fields(x)
    return d

@mcp.tool(annotations=READ_ONLY)
def get_insurer_checklist(insurer_id: str = "atlas_marine") -> dict:
    """Return one insurer's required-document checklist (exact lookup, read-only).
    Use when you need the list of documents an insurer requires and its notice-of-loss window.
    Input: insurer_id, one of atlas_marine, bluewater_mutual, keel_compass. Unknown IDs return an error. No side effects."""
    return tools.retrieve_checklist(insurer_id)

@mcp.tool(annotations=READ_ONLY)
def search_claim_guidance(query: str, topic: str = "", k: int = 3) -> list:
    """Search the synthetic claim-documentation guidance (TF-IDF ranking, read-only).
    Use to explain WHY a document or check matters. Do not use it to decide fault, coverage or payment: the KB does not cover that.
    Inputs: query (free text); topic (optional filter, e.g. damage_report, quantity, date); k = 1-10 results (clamped). No side effects."""
    return tools.retrieve(query, k=max(1, min(int(k), MAX_K)), topic=topic or None)

@mcp.tool(annotations=READ_ONLY)
def check_completeness(document_text: str, insurer_id: str = "atlas_marine") -> list:
    """Mark each checklist item present / missing / incomplete for a bundle (read-only).
    Input: document_text, documents separated by '--- Type (ID) ---' title lines (max 200,000 characters, 40 documents); insurer_id.
    Use run_claim_check instead when you need the whole review. No side effects."""
    return tools.check_completeness(_docs(document_text), tools.retrieve_checklist(insurer_id))

@mcp.tool(annotations=READ_ONLY)
def check_consistency(document_text: str) -> dict:
    """Reconcile carton counts (shipped = good + damaged + lost), compare duplicate documents and date order (read-only).
    Input: document_text in the same format as check_completeness. Returns conflicts with both source documents. No side effects."""
    f, r = tools.check_consistency(_docs(document_text)); return {"findings": f, "quantity_reconciliation": r}

@mcp.tool(annotations=READ_ONLY)
def build_timeline(document_text: str) -> list:
    """Build a dated, source-linked timeline; formal documents are 'confirmed', emails 'unverified' (read-only).
    Input: document_text in the same format as check_completeness. No side effects."""
    return tools.build_timeline(_docs(document_text))

@mcp.tool(annotations=READ_ONLY)
def run_claim_check(document_text: str, insurer_id: str = "atlas_marine") -> dict:
    """Run the full review: validation, shipment match, checklist, consistency, timeline, questions and packet (read-only).
    Use this for a complete answer. It stops and asks if a document belongs to another shipment.
    Never returns the coordinator's memory profile. Input limits as in check_completeness. No side effects."""
    t = time.perf_counter()
    o = graph.run(document_text, insurer_id, profile={})       # profile={}: MCP clients never read the coordinator's memory
    audit.log_run(o, document_text, insurer_id, actor="mcp_client", role="integration", latency_ms=(time.perf_counter() - t) * 1000,
                  action="mcp_run_claim_check")
    return {k: o.get(k) for k in ("outcome", "completeness", "findings", "timeline", "questions", "packet", "security_notices")}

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


if __name__ == "__main__":
    mcp.run()
