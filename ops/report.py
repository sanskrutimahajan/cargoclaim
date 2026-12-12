"""Operational health report from the audit log and the feedback log. Run weekly (or after each release):

    python ops/report.py                       # reads <CARGOCLAIM_DATA_DIR>/logs/*.jsonl, prints Markdown
    python ops/report.py --out ops/last_report.md

It turns logs into the signals defined in docs/DEPLOYMENT.md (SLO table), flags any signal outside its target, and lists the
recurring failure patterns behind negative feedback, which become new evaluation cases (the continuous-improvement loop).
"""
import argparse, json, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402

# signal -> (target text, test(value) -> True if healthy). Values are fractions or milliseconds as named.
SLO = {
    "p95_latency_ms (rule-based checks)": ("<= 500", lambda v: v <= 500),
    "valid_input_rate": (">= 0.95", lambda v: v >= 0.95),
    "security_notice_rate": ("<= 0.05 (a spike means someone is probing)", lambda v: v <= 0.05),
    "summary_withheld_rate (of LLM summaries)": ("<= 0.10", lambda v: v <= 0.10),
    "guardrail_hit_rate": ("<= 0.01", lambda v: v <= 0.01),
    "thumbs_up_share (n >= 10)": (">= 0.80", lambda v: v >= 0.80),
}


COORDINATOR_ACTIONS = ("security_notice_reviewed", "shipment_mismatch_confirmed", "document_removed", "requests_sent")


def load(path):
    rows = []
    try:
        for line in Path(path).read_text().splitlines():
            try: rows.append(json.loads(line))
            except ValueError: pass
    except OSError: pass
    return rows


def pct(xs, q): xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def summarize(audit, fb):
    checks = [r for r in audit if r.get("action") in ("claim_check", "api_check", "mcp_run_claim_check")]
    acts = Counter(r["action"] for r in audit if r.get("action") in COORDINATOR_ACTIONS)        # human decisions made in the UI
    n = len(checks)
    no_llm = [r["latency_ms"] for r in checks if not r.get("llm_summary")]
    llm = [r for r in checks if r.get("llm_summary")]
    ups = sum(f["rating"] == "up" for f in fb); downs = sum(f["rating"] == "down" for f in fb)
    by_trace = {r.get("trace_id"): r for r in checks if r.get("trace_id")}
    down_rows = [f for f in fb if f["rating"] == "down"]
    s = {"checks": n, "outcomes": dict(Counter(r.get("outcome") for r in checks)),
         "readiness": dict(Counter(r.get("readiness") for r in checks)),
         "p50_latency_ms": pct(no_llm, .5), "p95_latency_ms": pct(no_llm, .95),
         "valid_input_rate": (sum(r.get("outcome") != "response_only" for r in checks) / n) if n else None,
         "security_notice_rate": (sum(r.get("security_notices", 0) > 0 for r in checks) / n) if n else None,
         "guardrail_hit_rate": (sum(r.get("guardrail_hits", 0) > 0 for r in checks) / n) if n else None,
         "summary_withheld_rate": (sum(bool(r.get("summary_withheld")) for r in llm) / len(llm)) if llm else None,
         "coordinator_actions": dict(acts),
         "mismatch_confirm_share": (acts["shipment_mismatch_confirmed"] / (acts["shipment_mismatch_confirmed"] + acts["document_removed"]))
                                   if (acts["shipment_mismatch_confirmed"] + acts["document_removed"]) else None,
         "llm_summaries": len(llm), "thumbs_up": ups, "thumbs_down": downs,
         "thumbs_up_share": (ups / (ups + downs)) if (ups + downs) >= 10 else None,
         "down_reasons": dict(Counter(f.get("reason") for f in down_rows).most_common()),
         "down_context": dict(Counter(f"{by_trace[f['trace_id']].get('outcome')} / {by_trace[f['trace_id']].get('readiness')}"
                                      for f in down_rows if f.get("trace_id") in by_trace).most_common(5)),
         "versions": sorted({(r.get("app_version"), r.get("prompt_hash"), r.get("kb_hash")) for r in checks if r.get("app_version")}, key=str)}
    return s


def evaluate(s):
    vals = {"p95_latency_ms (rule-based checks)": s["p95_latency_ms"], "valid_input_rate": s["valid_input_rate"],
            "security_notice_rate": s["security_notice_rate"], "summary_withheld_rate (of LLM summaries)": s["summary_withheld_rate"],
            "guardrail_hit_rate": s["guardrail_hit_rate"], "thumbs_up_share (n >= 10)": s["thumbs_up_share"]}
    rows = []
    for name, (target, ok) in SLO.items():
        v = vals[name]
        rows.append((name, "no data" if v is None else (f"{v:.0f}" if "latency" in name else f"{v:.2f}"), target,
                     "n/a" if v is None else ("OK" if ok(v) else "ALERT")))
    return rows


def markdown(s, rows):
    L = ["# CargoClaim operations report", "", f"Claim checks analysed: **{s['checks']}**  ·  thumbs up {s['thumbs_up']} / down {s['thumbs_down']}", "",
         "| Signal | Value | Target | Status |", "|---|---|---|---|"] + [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows]
    L += ["", f"Outcomes: {s['outcomes']}", f"Readiness: {s['readiness']}"]
    L += [f"Coordinator decisions (reviewed notices, confirmed mismatches, removed documents): {s['coordinator_actions'] or 'none'}"]
    if s["mismatch_confirm_share"] is not None:
        L += [f"Of held claims resolved by a person, {s['mismatch_confirm_share']:.0%} were confirmed as belonging (the rest were removed). "
              "A high share over time suggests the shipment-ID rule is too strict or people are clicking through: review those cases."]
    L += ["", "## Recurring failure patterns (feed the next evaluation round)"]
    if s["down_reasons"]:
        L += [f"- Thumbs-down reasons, most common first: {s['down_reasons']}", f"- Where they happened (outcome / readiness): {s['down_context']}",
              "- Action: reproduce each as a new case in eval/cases.json (held-out first), fix, rerun `pytest`; the gate requires zero false 'ready'."]
    else:
        L += ["- No negative feedback yet."]
    L += ["", "## Versions seen in this period (app, prompt hash, knowledge-base hash)"] + [f"- {v}" for v in s["versions"]]
    alerts = [r for r in rows if r[3] == "ALERT"]
    L += ["", "## Verdict", "**ALERT: " + ", ".join(a[0] for a in alerts) + "**" if alerts else "All measured signals are within target."]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data-dir", default=str(config.DATA_DIR)); ap.add_argument("--out"); a = ap.parse_args()
    d = Path(a.data_dir) / "logs"
    s = summarize(load(d / "audit.jsonl"), load(d / "feedback.jsonl")); md = markdown(s, evaluate(s))
    if a.out: Path(a.out).write_text(md)
    print(md)


if __name__ == "__main__":
    main()
