"""Load and latency test for CargoClaim.

  python ops/loadtest.py                               # in-process: pipeline latency + throughput, 1 process
  python ops/loadtest.py --procs 4 --n 2000            # throughput when scaled across 4 worker processes
  python ops/loadtest.py --url https://YOUR-APP --key K --threads 16 --n 400    # end to end against a deployed API

Reports p50 / p95 / p99 latency (ms), throughput (claims/s) and errors. Each request uses a distinct claim text so the API
response cache cannot flatter the numbers. Run it on the machine you deploy to: numbers depend on the CPU.
"""
import argparse, json, statistics, sys, time
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from pathlib import Path
from urllib import request as urlreq, error as urlerr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BUNDLES = [(ROOT / "data" / "samples" / f"{n}.txt").read_text()
           for n in ("bl4471_incomplete", "bl4471_complete", "bl4471_wrong_shipment", "shortage_gl7788")]


def pct(xs, q): xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))]


def one_inproc(i):
    import graph
    t = time.perf_counter()
    try: graph.run(BUNDLES[i % len(BUNDLES)] + " " * i, profile={}); ok = True
    except Exception: ok = False
    return (time.perf_counter() - t) * 1000, ok


def one_http(args):
    i, url, key = args
    body = json.dumps({"documents": BUNDLES[i % len(BUNDLES)] + " " * i, "insurer_id": "atlas_marine"}).encode()
    req = urlreq.Request(url.rstrip("/") + "/v1/check", data=body, headers={"Content-Type": "application/json", "X-API-Key": key or ""})
    t = time.perf_counter()
    try:
        with urlreq.urlopen(req, timeout=60) as r: r.read(); ok = r.status == 200
    except urlerr.HTTPError as e: ok = False; e.read()
    except Exception: ok = False
    return (time.perf_counter() - t) * 1000, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=500); ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--threads", type=int, default=8); ap.add_argument("--url"); ap.add_argument("--key", default="")
    ap.add_argument("--json", action="store_true"); a = ap.parse_args()
    t0 = time.perf_counter()
    if a.url:
        with ThreadPoolExecutor(a.threads) as ex: res = list(ex.map(one_http, [(i, a.url, a.key) for i in range(a.n)]))
        mode = f"HTTP {a.url} ({a.threads} threads)"
    elif a.procs > 1:
        with Pool(a.procs) as p: res = p.map(one_inproc, range(a.n), chunksize=10)
        mode = f"in-process, {a.procs} worker processes"
    else:
        res = [one_inproc(i) for i in range(a.n)]; mode = "in-process, 1 process"
    wall = time.perf_counter() - t0
    lat = [r[0] for r in res if r[1]]; errs = sum(not r[1] for r in res)
    out = {"mode": mode, "requests": a.n, "errors": errs, "wall_s": round(wall, 2), "throughput_per_s": round(a.n / wall, 1),
           "p50_ms": round(pct(lat, .5), 2), "p95_ms": round(pct(lat, .95), 2), "p99_ms": round(pct(lat, .99), 2),
           "mean_ms": round(statistics.mean(lat), 2), "max_ms": round(max(lat), 2)}
    print(json.dumps(out) if a.json else "\n".join(f"{k:>16}: {v}" for k, v in out.items()))


if __name__ == "__main__":
    main()
