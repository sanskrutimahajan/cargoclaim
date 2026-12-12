import sys, json, graph
path = sys.argv[1] if len(sys.argv) > 1 else "data/samples/bl4471_incomplete.txt"
out = graph.run(open(path).read())
print("ENGINE:", graph.engine_name(), "| OUTCOME:", out["outcome"])
for t in out["trace"]: print(f"  Thought: {t['thought']}\n  Action : {t['action']}\n  Obs    : {t['observation']}\n")
print(json.dumps({k: out.get(k) for k in ("completeness","findings","timeline","questions","packet")}, indent=1))
