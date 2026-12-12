"""Observability in one small module, standard library only.

Logging   structured JSON lines to stdout (what container platforms collect), with a trace_id on every line.
Tracing   one trace per claim check; one span per workflow step (name, duration, ok/error, tool called).
Metrics   thread-safe counters, gauges and latency histograms, exported as Prometheus text (/metrics) or JSON.

No document text, party names or questions are ever logged. Only ids, counts, hashes and timings.
"""
import contextvars, json, logging, sys, threading, time, uuid
from bisect import bisect_left
import config

# ---------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    def format(self, r):
        d = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(r.created)) + f".{int(r.msecs):03d}Z", "level": r.levelname,
             "logger": r.name, "msg": r.getMessage(), "env": config.ENV}
        tid = _trace_id.get()
        if tid: d["trace_id"] = tid
        d.update(getattr(r, "fields", {}))
        if r.exc_info: d["error"] = self.formatException(r.exc_info).splitlines()[-1]
        return json.dumps(d, default=str)


class _StdoutHandler(logging.StreamHandler):
    """Always writes to the CURRENT sys.stdout (so test capture and container log collectors both see it)."""
    def __init__(self): super().__init__()
    @property
    def stream(self): return sys.stdout
    @stream.setter
    def stream(self, _): pass


def get_logger(name="cargoclaim"):
    log = logging.getLogger(name)
    if not log.handlers:
        h = _StdoutHandler(); h.setFormatter(JsonFormatter())
        log.addHandler(h); log.setLevel(config.LOG_LEVEL); log.propagate = False
    return log


def log_event(msg, level=logging.INFO, **fields):
    get_logger().log(level, msg, extra={"fields": fields})

# ---------------------------------------------------------------- tracing
_trace_id = contextvars.ContextVar("trace_id", default=None)


def start_trace(trace_id=None):
    tid = trace_id or uuid.uuid4().hex[:16]
    _trace_id.set(tid)
    return tid


def current_trace_id(): return _trace_id.get()


def finish_trace():
    _trace_id.set(None)


def traced(name, fn):
    """Wrap a workflow node: time it, count it, and add a span to the workflow state (a list with an append reducer).
    Spans live in the state, not in thread-local storage, so they are correct under LangGraph's own scheduling and under
    any number of concurrent requests. The node's own result is returned unchanged."""
    def wrapper(state):
        t = time.perf_counter()
        try:
            upd = fn(state)
        except Exception:
            METRICS.observe("cargoclaim_step_latency_ms", (time.perf_counter() - t) * 1000, step=name)
            METRICS.inc("cargoclaim_step_errors_total", step=name); raise
        ms = (time.perf_counter() - t) * 1000
        METRICS.observe("cargoclaim_step_latency_ms", ms, step=name)
        return {**upd, "spans": [{"step": name, "ms": round(ms, 2), "ok": True}]}
    wrapper.__name__ = getattr(fn, "__name__", name)
    return wrapper

# ---------------------------------------------------------------- metrics
BUCKETS = (5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000)


class Metrics:
    def __init__(self):
        self._lock = threading.Lock(); self.reset()

    def reset(self):
        with self._lock:
            self.counters, self.gauges, self.hist = {}, {}, {}

    @staticmethod
    def _key(name, labels): return (name, tuple(sorted(labels.items())))

    def inc(self, name, value=1, **labels):
        with self._lock:
            k = self._key(name, labels); self.counters[k] = self.counters.get(k, 0) + value

    def set(self, name, value, **labels):
        with self._lock: self.gauges[self._key(name, labels)] = value

    def observe(self, name, value, **labels):
        with self._lock:
            h = self.hist.setdefault(self._key(name, labels), {"counts": [0] * (len(BUCKETS) + 1), "sum": 0.0, "n": 0, "samples": []})
            h["counts"][bisect_left(BUCKETS, value)] += 1; h["sum"] += value; h["n"] += 1
            h["samples"].append(value)
            if len(h["samples"]) > 2000: del h["samples"][:1000]          # bounded memory; percentiles use the recent window

    def percentile(self, name, q, **labels):
        with self._lock:
            h = self.hist.get(self._key(name, labels))
            if not h or not h["samples"]: return None
            s = sorted(h["samples"]); return s[min(len(s) - 1, int(q * len(s)))]

    def counter_total(self, name, **match):
        with self._lock:
            return sum(v for (n, lab), v in self.counters.items() if n == name and all(dict(lab).get(a) == b for a, b in match.items()))

    def snapshot(self):
        with self._lock:
            fmt = lambda k: {"name": k[0], "labels": dict(k[1])}
            return {"counters": [{**fmt(k), "value": v} for k, v in self.counters.items()],
                    "gauges": [{**fmt(k), "value": v} for k, v in self.gauges.items()],
                    "histograms": [{**fmt(k), "count": h["n"], "sum_ms": round(h["sum"], 2)} for k, h in self.hist.items()]}

    def prometheus(self):
        def lab(t, extra=""):
            items = [f'{a}="{b}"' for a, b in t] + ([extra] if extra else [])
            return "{" + ",".join(items) + "}" if items else ""
        out = []
        with self._lock:
            for (n, t), v in sorted(self.counters.items()): out.append(f"{n}{lab(t)} {v}")
            for (n, t), v in sorted(self.gauges.items()): out.append(f"{n}{lab(t)} {v}")
            for (n, t), h in sorted(self.hist.items()):
                cum = 0
                for b, c in zip(BUCKETS, h["counts"]):
                    cum += c; out.append(f'{n}_bucket{lab(t, f"le={chr(34)}{b}{chr(34)}")} {cum}')
                out.append(f'{n}_bucket{lab(t, f"le={chr(34)}+Inf{chr(34)}")} {h["n"]}')
                out.append(f"{n}_sum{lab(t)} {round(h['sum'], 3)}"); out.append(f"{n}_count{lab(t)} {h['n']}")
        return "\n".join(out) + "\n"


METRICS = Metrics()
