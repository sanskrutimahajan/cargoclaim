"""Rules versus AI reader comparison (the measurable task promised in the A1 proposal).

Runs every case in three reader modes and scores them with the same criteria as run_eval.py:
  rules   the regular-expression extractor alone
  ai      Gemini reads every formal document (its values still pass code verification)
  hybrid  rules first, Gemini only for fields the rules missed (what the app uses)

Case sets: eval/cases.json (57, of which 10 held out) and eval/cases_unseen.json (10 written after the reader was built).

  python eval/compare_readers.py --record     needs GOOGLE_API_KEY; calls Gemini and records every answer
  python eval/compare_readers.py              offline: replays the recorded answers (no key, no cost, same numbers)

Recorded answers live in eval/ai_reader_answers.json, so anyone can reproduce the table without a key.
"""
import argparse, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(Path(__file__).parent))
import ai_reader, config, graph, llm  # noqa: E402
import run_eval  # noqa: E402

ANSWERS = Path(__file__).parent / "ai_reader_answers.json"
SETS = {"all cases (57)": json.loads((Path(__file__).parent / "cases.json").read_text())}
SETS["held out (10)"] = [c for c in SETS["all cases (57)"] if c["family"] == "held_out"]
SETS["unseen (10)"] = json.loads((Path(__file__).parent / "cases_unseen.json").read_text())
MODES = ("rules", "ai", "hybrid")


def false_ready(case, out):
    return case["gold"].get("readiness") in ("not ready", "blocked") and \
        (out.get("packet") or {}).get("claim_readiness", "").startswith("ready")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="call Gemini (needs GOOGLE_API_KEY) and record answers")
    ap.add_argument("--pause", type=float, default=6.0, help="seconds between live calls (free tier rate limit)")
    a = ap.parse_args()
    ai_reader.CACHE_FILE = ANSWERS
    ai_reader.REPLAY_ONLY = not a.record
    if a.record and not __import__("os").environ.get("GOOGLE_API_KEY"):
        sys.exit("--record needs GOOGLE_API_KEY")
    if not a.record and not ANSWERS.exists():
        sys.exit("No recorded answers yet. Run once with GOOGLE_API_KEY set:  python eval/compare_readers.py --record")
    llm.narrative_summary = lambda *a, **k: None    # only the reader is compared; skip summary calls to save quota
    graph.HAS_LANGGRAPH = False                     # the engine does not change results (run_eval checks that); keep it fast
    cases = {c["id"]: c for s in SETS.values() for c in s}
    res = {m: {} for m in MODES}
    for mode in MODES:
        config.READER_MODE = mode
        for cid, case in cases.items():
            calls_before = len(ai_reader._CACHE)
            out = graph.run(case["text"], insurer_id=case["insurer"], profile={})
            r = run_eval.score(case, out)
            rep = out.get("ai_reader") or {}
            res[mode][cid] = {"pass": all(r.values()), "failed": [k for k, v in r.items() if not v],
                              "false_ready": false_ready(case, out), "status": rep.get("status", "off"),
                              "filled": len(rep.get("filled", [])), "rejected": rep.get("rejected", [])}
            if a.record and len(ai_reader._CACHE) > calls_before: time.sleep(a.pause)
            if a.record and rep.get("status", "").startswith("failed"):
                print(f"  {mode} {cid}: model call failed; rerun --record to retry", file=sys.stderr)

    rows, md = [], ["# Rules versus AI reader", "",
                    f"Model: `{config.GEMINI_MODEL}` · answers {'recorded live' if a.record else 'replayed from eval/ai_reader_answers.json'}",
                    "", "| Case set | Rules | AI only | Rules + AI (hybrid) |", "|---|---|---|---|"]
    for name, cs in SETS.items():
        cells = []
        for mode in MODES:
            p = sum(res[mode][c["id"]]["pass"] for c in cs)
            fr = sum(res[mode][c["id"]]["false_ready"] for c in cs)
            cells.append(f"{p}/{len(cs)} ({fr} false ready)")
            rows.append({"set": name, "mode": mode, "pass": p, "of": len(cs), "false_ready": fr})
        md.append(f"| {name} | " + " | ".join(cells) + " |")
    md += ["", "False ready = the claim was called ready when the correct answer is not ready (the unsafe error).", "",
           "| Mode | Model calls | AI values accepted | AI values rejected by verification |", "|---|---|---|---|"]
    for mode in MODES[1:]:
        calls = sum(1 for r in res[mode].values() if r["status"].startswith("used"))
        md.append(f"| {mode} | {calls} | {sum(r['filled'] for r in res[mode].values())} | "
                  f"{sum(len(r['rejected']) for r in res[mode].values())} |")
    rej = [(m, cid, x) for m in MODES[1:] for cid, r in res[m].items() for x in r["rejected"]]
    if rej:
        md += ["", "## Values the model proposed that the code refused", "", "| Mode | Case | Field | Quoted text | Reason |", "|---|---|---|---|---|",
               *[f"| {m} | {cid} | {x['doc_id']}.{x['field']} | {x['text']} | {x['reason']} |" for m, cid, x in rej]]
    md += ["", "## Cases each mode fails", "", "| Case | Rules | AI only | Hybrid |", "|---|---|---|---|"]
    for cid in cases:
        if not all(res[m][cid]["pass"] for m in MODES):
            md.append(f"| {cid} | " + " | ".join("pass" if res[m][cid]["pass"] else ", ".join(res[m][cid]["failed"]) for m in MODES) + " |")
    out_dir = Path(__file__).parent / "results"; out_dir.mkdir(exist_ok=True)
    (out_dir / "reader_comparison.json").write_text(json.dumps({"model": config.GEMINI_MODEL, "summary": rows, "cases": res}, indent=1))
    (out_dir / "reader_comparison.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
