"""End-to-end workflow. One declarative graph definition, two runners:
LangGraph if installed, otherwise a minimal built-in runner (same nodes, same edges, same routing)."""
import operator
from functools import lru_cache
from typing import TypedDict, Annotated
import time
import tools, memory, llm, security, observability, ai_reader
from observability import METRICS, log_event
try:
    from langgraph.graph import StateGraph, END
    HAS_LANGGRAPH = True
except ImportError:
    HAS_LANGGRAPH = False

class State(TypedDict, total=False):
    raw_text: str; insurer_id: str; profile: dict; checklist: dict
    docs: list; shipment_id: str; shipper: str; mismatches: list
    completeness: list; findings: list; recon: dict; timeline: list
    questions: list; packet: dict; summary: str; guardrail_hits: list
    security_notices: list; input_error: str; summary_withheld: str
    ai_reader: dict                                # what the AI reader filled, rejected or skipped
    reviewed: list; confirmed: list; confirmed_mismatches: list    # coordinator decisions (keys from security.content_key)
    outcome: str                                   # response_only | asked_user | packet_ready
    want_summary: bool                             # False for desk rows: status only, no LLM summary call
    trace: Annotated[list, operator.add]           # ReAct-style Thought / Action / Observation log
    spans: Annotated[list, operator.add]           # per-step timings (observability)

def T(thought, action, obs): return {"trace": [{"thought": thought, "action": action, "observation": obs}]}

# ---------------- nodes (each = one reasoning step + one tool call) ----------------
def ingest(s):
    prof = s["profile"] if s.get("profile") is not None else memory.load_profile()
    insurer = s.get("insurer_id") or prof.get("default_insurer", "atlas_marine")
    text = security.normalize(s.get("raw_text", ""))
    err = security.check_size(text)                           # input validation before any parsing
    docs = [] if err else tools.parse_documents(text)
    notices = [{"doc_id": d["doc_id"], "kind": "unsafe_title", "note": d["id_notice"]} for d in docs if d.get("id_notice")]
    notices += security.scan_injection(docs)
    reviewed = set(s.get("reviewed") or ())
    for n in notices:
        if n.get("key") in reviewed: n["reviewed"] = True          # a person read it; it no longer blocks "ready"
    return {"docs": docs, "profile": prof, "insurer_id": insurer, "security_notices": notices, "input_error": err or "", **T(
        "Validate and normalise the upload, parse it into documents, flag instruction-like text; load memory profile.",
        "check_size() + parse_documents() + scan_injection()",
        err or f"{len(docs)} documents found; {len(notices)} security notices")}

def extract(s):
    for d in s["docs"]: d["fields"] = tools.extract_fields(d)
    rep = ai_reader.read(s["docs"], s.get("security_notices", []))     # Gemini reads what the rules missed; code verifies it
    ai = f"AI reader {rep['status']}"
    if rep["filled"]: ai += ": filled " + ", ".join(f"{x['doc_id']}.{x['field']}" for x in rep["filled"])
    if rep["rejected"]: ai += "; rejected " + ", ".join(f"{x['doc_id']}.{x['field']} ({x['reason']})" for x in rep["rejected"])
    return {"docs": s["docs"], "ai_reader": rep, **T(
            "Pull key fields with the rules; ask the AI reader only about fields the rules could not read, and keep "
            "an AI value only if its quoted words are in the document and convert cleanly.",
            "extract_fields() + ai_reader.read()",
            "; ".join(f"{d['doc_id']}: {len(d['fields'])} fields" for d in s["docs"]) + " | " + ai)}

def match(s):
    primary, mism = tools.match_shipment(s["docs"])
    shipper = tools.find_shipper(s["docs"])
    by_id = {d["doc_id"]: d for d in s["docs"]}
    for m in mism: m["key"] = security.content_key(by_id[m["doc_id"]], m["found"], m["expected"])
    ok = set(s.get("confirmed") or ())
    confirmed = [m for m in mism if m["key"] in ok]              # coordinator said "it belongs here": continue, but keep it on record
    mism = [m for m in mism if m["key"] not in ok]
    return {"shipment_id": primary, "shipper": shipper, "mismatches": mism, "confirmed_mismatches": confirmed,
            **T("Confirm every document describes the same shipment.", "match_shipment()",
                f"primary={primary}; shipper={shipper}; mismatches={[m['doc_id'] for m in mism] or 'none'}"
                + (f"; confirmed by coordinator={[m['doc_id'] for m in confirmed]}" if confirmed else ""))}

def completeness(s):
    cl = tools.retrieve_checklist(s["insurer_id"])           # RAG: exact lookup of insurer requirements
    comp = tools.check_completeness(s["docs"], cl)
    miss = [c["item"] for c in comp if c["status"] != "present"]
    return {"checklist": cl, "completeness": comp, **T(f"Retrieve {cl['insurer_name']} checklist v{cl['version']} and compare.",
            "retrieve_checklist() + check_completeness()", f"missing/incomplete: {miss or 'none'}")}

def consistency(s):
    f, recon = tools.check_consistency(s["docs"])
    for x in f: x["basis"] = tools.cite(x["note"] + " " + x["field"], x["field"])      # RAG: cite the rule applied
    return {"findings": f, "recon": recon, **T("Reconcile quantities; check date order; retrieve the rule behind each finding.",
            "check_consistency() + retrieve()", f"{sum(x['type']=='conflict' for x in f)} conflicts, "
            f"{sum(x['type']=='info' for x in f)} notes; cited {[x['basis']['kb_id'] for x in f if x['basis']] or 'none'}")}

def timeline(s):
    t = tools.build_timeline(s["docs"])
    return {"timeline": t, **T("Build a dated, source-linked timeline; separate confirmed from unverified.", "build_timeline()", f"{len(t)} events")}

def questions(s):
    q = tools.draft_questions(s["completeness"], s["findings"], s.get("mismatches", []), s.get("profile"), s.get("shipper"))
    return {"questions": q, **T("Issues exist: ask, don't guess. Memory puts recurring gaps first; retrieve guidance to explain each ask.",
            "draft_questions() + retrieve()", f"{len(q)} questions; cited {[x['basis']['kb_id'] for x in q if x['basis']]}")}

def packet(s):
    notices = s.get("security_notices", [])
    p = tools.assemble_packet(s["shipment_id"], s["completeness"], s["findings"], s.get("mismatches", []),
                              s.get("questions", []), s.get("recon"), s["docs"], s["checklist"], notices,
                              confirmed=s.get("confirmed_mismatches", []))
    names = tools.party_names(s["docs"])
    text = " ".join(map(str, [p, s["findings"], s.get("questions", [])]))
    hits = tools.guardrail_scan(text, names)
    summ = llm.narrative_summary(p, s["findings"], s.get("questions", [])) if not hits and s.get("want_summary", True) else None
    withheld = llm.check_summary(summ, p["guidance_cited"], names) if summ else ""   # output filter on the LLM text
    return {"packet": p, "guardrail_hits": hits, "summary": "" if withheld else (summ or ""), "summary_withheld": withheld,
            "outcome": "packet_ready", **T(
        "Assemble packet; scan it and any LLM summary (no cause/fault/coverage/payout, only real KB citations).",
        "assemble_packet() + guardrail_scan()",
        f"readiness={p['claim_readiness']}; guardrail hits={hits or 'none'}" + (f"; summary withheld: {withheld}" if withheld else ""))}

def ask_no_docs(s):
    msg = s.get("input_error") or ("No documents found. Please upload the claim documents, each starting with a title line "
                                   "such as '--- Bill of Lading (BOL-4471) ---'.")
    return {"outcome": "response_only", "questions": [{"about": "upload", "question": msg}],
            **T("Nothing safe to analyze: respond, do not act.", "(no tool)", "rejected input" if s.get("input_error") else "asked for upload")}

def flag_and_ask(s):
    q = tools.draft_questions([], [], s["mismatches"], s.get("profile"), s.get("shipper"))
    return {"outcome": "asked_user", "questions": q, "packet": {"claim_readiness": "blocked: shipment ID mismatch",
            "unresolved_issues": [f"{m['doc_id']} is for shipment {m['found']}, not {m['expected']}" for m in s["mismatches"]]},
            **T("A document may belong to another shipment: stop and ask rather than mix evidence.", "draft_questions() + retrieve()",
                f"{len(q)} questions; cited {[x['basis']['kb_id'] for x in q if x['basis']]}")}

# ---------------- routing (the conditional logic) ----------------
def route_after_ingest(s): return "extract" if s["docs"] else "ask_no_docs"
def route_after_match(s):  return "flag_and_ask" if s["mismatches"] else "completeness"
def route_after_timeline(s):
    issues = any(c["status"] != "present" for c in s["completeness"]) or any(f["type"] == "conflict" for f in s["findings"])
    return "questions" if issues else "packet"

NODES = dict(ingest=ingest, extract=extract, match=match, completeness=completeness, consistency=consistency,
             timeline=timeline, questions=questions, packet=packet, ask_no_docs=ask_no_docs, flag_and_ask=flag_and_ask)
NODES = {name: observability.traced(name, fn) for name, fn in NODES.items()}      # every step is timed and recorded as a span
EDGES = {"extract": "match", "completeness": "consistency", "consistency": "timeline", "questions": "packet",
         "packet": "END", "ask_no_docs": "END", "flag_and_ask": "END"}
CONDITIONAL = {"ingest": (route_after_ingest, {"extract": "extract", "ask_no_docs": "ask_no_docs"}),
               "match": (route_after_match, {"flag_and_ask": "flag_and_ask", "completeness": "completeness"}),
               "timeline": (route_after_timeline, {"questions": "questions", "packet": "packet"})}
ENTRY = "ingest"

def _run_simple(state):
    node = ENTRY
    while node != "END":
        upd = NODES[node](state)
        for k, v in upd.items():
            state[k] = (state.get(k, []) + v) if k in ("trace", "spans") else v
        if node in CONDITIONAL:
            fn, mp = CONDITIONAL[node]; node = mp[fn(state)]
        else: node = EDGES[node]
    return state

@lru_cache(maxsize=1)
def _build_langgraph():                       # compiled once, reused for every claim
    g = StateGraph(State)
    for n, f in NODES.items(): g.add_node(n, f)
    g.set_entry_point(ENTRY)
    for a, b in EDGES.items(): g.add_edge(a, END if b == "END" else b)
    for a, (fn, mp) in CONDITIONAL.items(): g.add_conditional_edges(a, fn, mp)
    return g.compile()

def run(raw_text, insurer_id=None, profile=None, reviewed=(), confirmed=(), summary=True):
    """reviewed / confirmed: keys of security notices a coordinator marked as reviewed and of shipment-ID mismatches
    they confirmed. Both come from explicit button clicks in the UI and are written to the audit log there."""
    state = {"raw_text": raw_text, "trace": [], "spans": [], "reviewed": list(reviewed), "confirmed": list(confirmed),
             "want_summary": summary}
    if insurer_id: state["insurer_id"] = insurer_id
    if profile is not None: state["profile"] = profile
    trace_id, t = observability.start_trace(), time.perf_counter()
    try:
        out = dict(_build_langgraph().invoke(state) if HAS_LANGGRAPH else _run_simple(state))
    except Exception as e:
        METRICS.inc("cargoclaim_runs_total", outcome="error", readiness="none")
        log_event("claim_check_failed", level=40, error=type(e).__name__, duration_ms=round((time.perf_counter() - t) * 1000, 1))
        observability.finish_trace(); raise
    ms = (time.perf_counter() - t) * 1000
    observability.finish_trace()
    out.update(trace_id=trace_id, latency_ms=round(ms, 2))
    ready = (out.get("packet") or {}).get("claim_readiness", "none")
    METRICS.inc("cargoclaim_runs_total", outcome=out.get("outcome", "none"), readiness="ready" if ready.startswith("ready") else "not_ready")
    METRICS.observe("cargoclaim_run_latency_ms", ms)
    METRICS.inc("cargoclaim_documents_total", len(out.get("docs", [])))
    if out.get("security_notices"): METRICS.inc("cargoclaim_security_notices_total", len(out["security_notices"]))
    if out.get("guardrail_hits"): METRICS.inc("cargoclaim_guardrail_hits_total", len(out["guardrail_hits"]))
    if out.get("summary_withheld"): METRICS.inc("cargoclaim_summary_withheld_total")
    return out


def engine_name():
    return "LangGraph" if HAS_LANGGRAPH else "built-in fallback runner (install langgraph to use LangGraph)"
