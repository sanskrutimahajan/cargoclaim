"""Append-only audit log: one JSON line per claim check, for traceability without storing claim content.

Stored: who ran it (actor, role), when, which insurer, a SHA-256 of the input (proves which bundle was checked
without keeping it), counts, outcome, readiness, guardrail and security results, engine and latency.
Not stored: document text, party names, questions. Those stay in the coordinator's session.
In production this would go to a write-once store (e.g. object storage with retention lock) with access limited
to the auditor role; here it is a local file ignored by git.
"""
import hashlib, json
import config, versioning
from observability import METRICS, log_event
from datetime import datetime, timezone
from pathlib import Path

LOG = config.DATA_DIR / "logs" / "audit.jsonl"


def log_run(out, raw_text, insurer, actor, role, latency_ms, action="claim_check"):
    import graph
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "actor": actor, "role": role, "action": action,
           "insurer": insurer, "input_sha256": hashlib.sha256((raw_text or "").encode()).hexdigest(),
           "documents": len(out.get("docs", [])), "outcome": out.get("outcome"),
           "readiness": (out.get("packet") or {}).get("claim_readiness"), "questions": len(out.get("questions", [])),
           "guardrail_hits": len(out.get("guardrail_hits", [])), "security_notices": len(out.get("security_notices", [])),
           "notices_reviewed": sum(bool(n.get("reviewed")) for n in out.get("security_notices", [])),
           "mismatches_confirmed": len(out.get("confirmed_mismatches", [])),
           "summary_withheld": bool(out.get("summary_withheld")), "llm_summary": bool(out.get("summary") or out.get("summary_withheld")),
           "engine": graph.engine_name().split(" ")[0], "latency_ms": round(latency_ms, 1),
           "trace_id": out.get("trace_id"), "app_version": versioning.APP_VERSION, "prompt_hash": versioning.prompt_hash(), "kb_hash": versioning.kb_hash()}
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f: f.write(json.dumps(rec) + "\n")
    except OSError:
        pass                                   # logging must never break the claim check
    log_event("claim_check", **{k: v for k, v in rec.items() if k not in ("ts", "input_sha256")})   # same record to stdout for the log collector
    return rec


def log_action(action, raw_text, actor, role, doc_id, **extra):
    """A coordinator decision (security notice reviewed, mismatch confirmed, document removed). Only the document ID
    and a hash of the bundle are stored, never its text."""
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "actor": actor, "role": role, "action": action,
           "doc_id": doc_id, "input_sha256": hashlib.sha256((raw_text or "").encode()).hexdigest(), **extra}
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f: f.write(json.dumps(rec) + "\n")
    except OSError:
        pass
    METRICS.inc("cargoclaim_coordinator_actions_total", action=action)
    log_event("coordinator_action", action=action, doc_id=doc_id, actor=actor, role=role)      # ids only, never document text
    return rec


def read_records(action_prefix="", actor=None, limit=50):
    """The newest audit records, optionally only one actor's and only actions with a prefix. Records never hold
    document text, only hashes, ids and counts."""
    try: lines = LOG.read_text().splitlines()
    except OSError: return []
    out = []
    for line in reversed(lines):
        try: r = json.loads(line)
        except ValueError: continue
        if str(r.get("action", "")).startswith(action_prefix) and (actor is None or r.get("actor") == actor):
            out.append(r)
            if len(out) >= limit: break
    return out
