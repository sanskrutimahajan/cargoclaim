"""CargoClaim REST API (second entry point, next to the Streamlit UI). Stateless, so it scales horizontally.

Run locally:   flask --app api run         Production:   gunicorn -c deploy/gunicorn.conf.py api:app

  GET  /healthz     liveness   (process is up)
  GET  /readyz      readiness  (knowledge bases load, data dir writable, LLM breaker state)
  GET  /version     app / prompt / knowledge-base / model versions
  GET  /metrics     Prometheus text (needs the API key when keys are configured)
  POST /v1/check    {"documents": "<claim text>", "insurer_id": "atlas_marine"}  -> review packet
  POST /v1/feedback {"trace_id": "...", "rating": "up|down", "reason": "..."}

Coordinator decisions (mark a flagged document reviewed, confirm or remove a mismatched document) exist only in the UI and
are never accepted here: extra JSON fields such as reviewed/confirmed are ignored, so an API client cannot clear a hold.

Security: API key (constant-time compare), fail-closed in prod when no key is configured, per-key rate limit, body-size
limit before parsing, no stack traces or document text in errors, the user's memory profile is never read or returned.
"""
import hashlib, hmac, os, threading, time, uuid
from collections import OrderedDict, deque
from flask import Flask, Response, jsonify, request
import config, feedback, graph, observability, tools, versioning, audit
from observability import METRICS, log_event

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = config.MAX_BODY_BYTES
RESULT_KEYS = ("outcome", "completeness", "findings", "timeline", "questions", "packet", "security_notices", "summary", "summary_withheld")

# ---------------------------------------------------------------- helpers
_cache, _cache_lock = OrderedDict(), threading.Lock()
_hits, _hits_lock = {}, threading.Lock()


def _err(status, code, message, **extra):
    return jsonify({"error": code, "message": message, **extra}), status


def _caller():
    """Returns (caller_id, error_response). caller_id is a short hash, never the key itself."""
    given = request.headers.get("X-API-Key") or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if config.API_KEYS:
        if not any(hmac.compare_digest(given.encode(), k.encode()) for k in config.API_KEYS):
            METRICS.inc("cargoclaim_api_rejected_total", reason="unauthorized")
            return None, _err(401, "unauthorized", "A valid API key is required (X-API-Key header).")
        return "key:" + hashlib.sha256(given.encode()).hexdigest()[:8], None
    if config.ENV == "prod":                                    # fail closed: never run an open API in production
        return None, _err(503, "not_configured", "API keys are not configured on this server.")
    return "ip:" + (request.remote_addr or "unknown"), None


def _rate_limited(caller):
    now = time.monotonic()
    with _hits_lock:
        q = _hits.setdefault(caller, deque())
        while q and now - q[0] > 60: q.popleft()
        if len(q) >= config.RATE_LIMIT_PER_MIN:
            return max(1, int(60 - (now - q[0])))
        q.append(now)
    return 0


def _cache_get(k):
    with _cache_lock:
        if k in _cache: _cache.move_to_end(k); return _cache[k]


def _cache_put(k, v):
    with _cache_lock:
        _cache[k] = v; _cache.move_to_end(k)
        while len(_cache) > config.CACHE_SIZE: _cache.popitem(last=False)


@app.before_request
def _start():
    request.environ["cc_start"] = time.perf_counter()


@app.after_request
def _record(resp):
    ms = (time.perf_counter() - request.environ.get("cc_start", time.perf_counter())) * 1000
    route = request.url_rule.rule if request.url_rule else "unmatched"
    METRICS.inc("cargoclaim_api_requests_total", route=route, status=str(resp.status_code))
    METRICS.observe("cargoclaim_api_latency_ms", ms, route=route)
    resp.headers["X-Content-Type-Options"] = "nosniff"; resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(413)
def _too_big(_): return _err(413, "payload_too_large", f"Request body is over {config.MAX_BODY_BYTES:,} bytes.")


@app.errorhandler(404)
def _nf(_): return _err(404, "not_found", "No such endpoint.")


@app.errorhandler(405)
def _na(_): return _err(405, "method_not_allowed", "Method not allowed.")


@app.errorhandler(Exception)
def _boom(e):
    rid = uuid.uuid4().hex[:16]
    log_event("unhandled_error", level=40, error=type(e).__name__, request_id=rid, route=request.path)
    return _err(500, "internal_error", "Something went wrong. Quote this request_id to the operator.", request_id=rid)

# ---------------------------------------------------------------- probes
@app.get("/healthz")
def healthz(): return jsonify(status="ok")


@app.get("/readyz")
def readyz():
    problems = []
    try:
        for i in tools.CHECKLISTS: tools.load_checklist(i)
        tools.load_kb()
    except Exception as e: problems.append(f"knowledge base: {type(e).__name__}")
    try:
        d = config.DATA_DIR / "logs"; d.mkdir(parents=True, exist_ok=True)
        probe = d / f".ready-{uuid.uuid4().hex[:6]}"; probe.write_text("x"); probe.unlink()
    except OSError as e: problems.append(f"data dir not writable: {type(e).__name__}")
    import llm
    body = {"status": "ready" if not problems else "not_ready", "problems": problems,
            "llm": {"enabled": bool(os.environ.get("GOOGLE_API_KEY")), "breaker": llm.BREAKER.state}}   # an open breaker degrades, it does not make us unready
    return jsonify(body), (200 if not problems else 503)


@app.get("/version")
def version(): return jsonify(versioning.provenance())


@app.get("/metrics")
def metrics():
    caller, err = _caller()
    if err: return err
    return Response(METRICS.prometheus(), mimetype="text/plain; version=0.0.4")

# ---------------------------------------------------------------- API
@app.post("/v1/check")
def check():
    caller, err = _caller()
    if err: return err
    wait = _rate_limited(caller)
    if wait:
        METRICS.inc("cargoclaim_api_rejected_total", reason="rate_limited")
        r = _err(429, "rate_limited", "Too many requests. Retry later.", retry_after_s=wait); r[0].headers["Retry-After"] = str(wait); return r
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("documents"), str) or not body["documents"].strip():
        return _err(400, "bad_request", 'Send JSON like {"documents": "--- Bill of Lading (BOL-1) ---\\n...", "insurer_id": "atlas_marine"}.')
    insurer = body.get("insurer_id", "atlas_marine")
    if not isinstance(insurer, str) or insurer not in tools.CHECKLISTS: return _err(400, "unknown_insurer", f"insurer_id must be one of {sorted(tools.CHECKLISTS)}.")
    key = hashlib.sha256((insurer + "\x00" + body["documents"]).encode()).hexdigest()
    cached = _cache_get(key)
    if cached is not None:
        METRICS.inc("cargoclaim_api_cache_total", result="hit")
        r = jsonify(cached); r.headers["X-Cache"] = "HIT"; return r
    METRICS.inc("cargoclaim_api_cache_total", result="miss")
    out = graph.run(body["documents"], insurer_id=insurer, profile={})          # profile={}: the API is stateless and never reads memory
    audit.log_run(out, body["documents"], insurer, actor=caller, role="integration", latency_ms=out["latency_ms"], action="api_check")
    result = {k: out.get(k) for k in RESULT_KEYS}
    result.update(trace_id=out["trace_id"], latency_ms=out["latency_ms"], spans=out["spans"], version=versioning.APP_VERSION)
    if not out.get("summary"): result.pop("summary", None)
    _cache_put(key, result)
    r = jsonify(result); r.headers["X-Cache"] = "MISS"; return r


@app.post("/v1/feedback")
def post_feedback():
    caller, err = _caller()
    if err: return err
    b = request.get_json(silent=True) or {}
    try:
        rec = feedback.record(b.get("trace_id"), b.get("rating"), b.get("reason"), source="api")
    except ValueError as e:
        return _err(400, "bad_request", str(e))
    return jsonify(status="recorded", trace_id=rec["trace_id"]), 201


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
