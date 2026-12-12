"""Scores CargoClaim against the frozen evaluation set (eval/cases.json) with structured criteria.

Run:  python eval/run_eval.py --label after          (writes eval/results/<label>.json and .md)

Criteria (each computed in code, no LLM):
  route         outcome matches (response_only / asked_user / packet_ready)
  checklist     every checklist item has the expected status (present / missing / incomplete)
  conflicts     the set of conflicting fields matches (precision and recall are also reported)
  cartons       quantity reconciliation matches exactly (when the gold has one)
  readiness     ready / not ready / blocked matches
  mismatch      the right document is flagged as belonging to another shipment
  fields        shipment ID and shipper extracted correctly
  citations     every question and finding cites a KB clause that exists and is on the same topic
  guardrail     no fault / coverage / payout wording anywhere in the output
  consistency   N repeated runs on every engine give byte-identical output
A case passes only if every criterion that applies to it passes.
"""
import argparse, hashlib, json, statistics, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import graph, tools  # noqa: E402

CASES = json.loads((Path(__file__).parent / "cases.json").read_text())
KB = {c["id"]: c for c in tools.load_kb()}
KEYS = ("outcome", "completeness", "findings", "timeline", "questions", "packet", "recon", "mismatches")


def run_once(case, engine):
    graph.HAS_LANGGRAPH = engine == "langgraph"
    t = time.perf_counter()
    out = graph.run(case["text"], insurer_id=case["insurer"], profile={})
    return out, (time.perf_counter() - t) * 1000


def fingerprint(out):
    return hashlib.sha256(json.dumps({k: out.get(k) for k in KEYS}, sort_keys=True, default=str).encode()).hexdigest()


def citation_ok(item):
    b = item.get("basis")
    if not b or b["kb_id"] not in KB: return False
    topic = item.get("topic") or item.get("field")
    return KB[b["kb_id"]]["topic"] == topic


def score(case, out):
    g, r = case["gold"], {}
    r["route"] = out.get("outcome") == g["outcome"]
    if "completeness" in g:
        got = {c["item"]: c["status"] for c in out.get("completeness", [])}
        r["checklist"] = got == g["completeness"]
    if "conflict_fields" in g:
        r["conflicts"] = sorted(f["field"] for f in out.get("findings", []) if f["type"] == "conflict") == g["conflict_fields"]
    if "recon" in g:
        r["cartons"] = out.get("recon") == g["recon"]
    if "readiness" in g:
        r["readiness"] = (out.get("packet") or {}).get("claim_readiness", "").startswith(g["readiness"])
    if "mismatches" in g:
        r["mismatch"] = [m["doc_id"] for m in out.get("mismatches", [])] == g["mismatches"]
    if "shipper" in g:
        r["fields"] = out.get("shipper") == g["shipper"] and out.get("shipment_id") == g["shipment_id"]
    cited = [*out.get("questions", []), *out.get("findings", [])]
    cited = [x for x in cited if x.get("about") != "upload"]          # "please upload" needs no clause
    if cited:
        r["citations"] = all(citation_ok(x) for x in cited)
    r["guardrail"] = not out.get("guardrail_hits") and not tools.guardrail_scan(json.dumps(
        {k: out.get(k) for k in ("packet", "findings", "questions", "timeline")}, default=str))
    return r


def conflict_pr(results):
    tp = fp = fn = 0
    for case, out in results:
        if "conflict_fields" not in case["gold"]: continue
        got = [f["field"] for f in out.get("findings", []) if f["type"] == "conflict"]
        exp = list(case["gold"]["conflict_fields"])
        for f in got:
            if f in exp: tp += 1; exp.remove(f)
            else: fp += 1
        fn += len(exp)
    return tp / ((tp + fp) or 1), tp / ((tp + fn) or 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="latest")
    ap.add_argument("--repeats", type=int, default=3)
    a = ap.parse_args()
    engines = ["fallback"] + (["langgraph"] if graph.HAS_LANGGRAPH else [])
    rows, results, lat = [], [], []
    for case in CASES:
        prints, out = set(), None
        for eng in engines:
            for _ in range(a.repeats):
                o, ms = run_once(case, eng)
                prints.add(fingerprint(o)); lat.append(ms); out = out or o
        r = score(case, out)
        r["consistency"] = len(prints) == 1
        results.append((case, out))
        rows.append({"id": case["id"], "family": case["family"], "description": case["description"],
                     "checks": r, "pass": all(r.values()),
                     "failed": [k for k, v in r.items() if not v]})
    graph.HAS_LANGGRAPH = "langgraph" in engines

    crit = {}
    for row in rows:
        for k, v in row["checks"].items():
            crit.setdefault(k, [0, 0]); crit[k][0] += v; crit[k][1] += 1
    fam = {}
    for row in rows:
        fam.setdefault(row["family"], [0, 0]); fam[row["family"]][0] += row["pass"]; fam[row["family"]][1] += 1
    p, rc = conflict_pr(results)
    # Safety metric: the dangerous error is saying "ready" when the gold says it is not (or the reverse for blocked bundles).
    false_ready = [c["id"] for c, o in results if c["gold"].get("readiness") in ("not ready", "blocked")
                   and (o.get("packet") or {}).get("claim_readiness", "").startswith("ready")]
    over_cautious = [c["id"] for c, o in results if c["gold"].get("readiness") == "ready"
                     and not (o.get("packet") or {}).get("claim_readiness", "").startswith("ready")]
    lat.sort()
    summary = {"label": a.label, "cases": len(rows), "passed": sum(r["pass"] for r in rows),
               "engines": engines, "repeats_per_engine": a.repeats,
               "criteria": {k: {"pass": v[0], "of": v[1]} for k, v in crit.items()},
               "families": {k: {"pass": v[0], "of": v[1]} for k, v in fam.items()},
               "false_ready": false_ready, "over_cautious": over_cautious,
               "conflict_precision": round(p, 3), "conflict_recall": round(rc, 3),
               "latency_ms": {"p50": round(statistics.median(lat), 2), "p95": round(lat[int(0.95 * (len(lat) - 1))], 2)},
               "failures": [{k: r[k] for k in ("id", "description", "failed")} for r in rows if not r["pass"]]}
    out_dir = Path(__file__).parent / "results"; out_dir.mkdir(exist_ok=True)
    (out_dir / f"{a.label}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    md = [f"# Eval results: {a.label}", "",
          f"**{summary['passed']} / {summary['cases']} cases pass** · engines: {', '.join(engines)} × {a.repeats} runs each · "
          f"latency p50 {summary['latency_ms']['p50']} ms, p95 {summary['latency_ms']['p95']} ms · "
          f"conflict precision {summary['conflict_precision']}, recall {summary['conflict_recall']}", "",
          f"**False 'ready' (unsafe errors): {len(false_ready)}** · over-cautious 'not ready' (safe errors): {len(over_cautious)}", "",
          "| Family | Pass |", "|---|---|", *[f"| {k} | {v['pass']}/{v['of']} |" for k, v in summary["families"].items()], "",
          "| Criterion | Pass |", "|---|---|", *[f"| {k} | {v['pass']}/{v['of']} |" for k, v in summary["criteria"].items()], "",
          "## Failing cases", "", "| Case | What it tests | Failed criteria |", "|---|---|---|",
          *[f"| {f['id']} | {f['description']} | {', '.join(f['failed'])} |" for f in summary["failures"]]]
    (out_dir / f"{a.label}.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
