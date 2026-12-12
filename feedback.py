"""User feedback, the input to the continuous-improvement loop.

Privacy by design: a rating and a reason from a fixed list, tied to a trace_id. No free text, no document content,
so feedback can be analysed without exposing claim data. The trace_id links it to the (content-free) audit record."""
import json, re, time
import config
from observability import METRICS, log_event

PATH = config.DATA_DIR / "logs" / "feedback.jsonl"
RATINGS = ("up", "down")
REASONS = ("missed_issue", "false_alarm", "unclear_request", "wrong_extraction", "other")
TRACE = re.compile(r"^[0-9a-f]{16}$")


def record(trace_id, rating, reason=None, source="ui"):
    if not TRACE.match(str(trace_id or "")): raise ValueError("unknown trace_id")
    if rating not in RATINGS: raise ValueError(f"rating must be one of {RATINGS}")
    if rating == "down" and reason not in REASONS: raise ValueError(f"a thumbs-down needs a reason from {REASONS}")
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "trace_id": trace_id, "rating": rating,
           "reason": reason if rating == "down" else None, "source": source}
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with PATH.open("a") as f: f.write(json.dumps(rec) + "\n")
    except OSError:
        pass                                                   # feedback must never break the app
    METRICS.inc("cargoclaim_feedback_total", rating=rating, reason=rec["reason"] or "none")
    log_event("feedback", **{k: v for k, v in rec.items() if k != "ts"})
    return rec
