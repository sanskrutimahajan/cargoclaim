# CargoClaim: deployment, scaling, MLOps and continuous improvement (Assignment 6)

CargoClaim checks a cargo-damage claim bundle against an insurer's checklist. It never decides fault, coverage or payout.
This document covers how it is packaged and deployed, how it scales and fails safely, how it is maintained, and how it is monitored and improved.

## 1. What was added in Assignment 6

| Area | Files | What it does |
|---|---|---|
| Packaging | `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `requirements-runtime.txt`, `.env.example` | One non-root image, two entry points (UI and API), configured only by environment variables |
| REST API | `api.py`, `deploy/gunicorn.conf.py` | `/v1/check`, `/v1/feedback`, `/healthz`, `/readyz`, `/version`, `/metrics`; API key, rate limit, size limit, cache |
| Observability | `observability.py`, `audit.py` | JSON logs with a trace id, one span per workflow step, Prometheus metrics |
| Reliability | `resilience.py`, `llm.py`, `memory.py` | Timeouts, retries with backoff, circuit breaker, graceful degradation, atomic writes |
| MLOps | `versioning.py`, `VERSION`, `CHANGELOG.md`, `.github/workflows/ci.yml` | Prompt, rules and app versions stamped on every run; CI gates every change |
| Improvement loop | `feedback.py`, `ops/report.py`, UI "Useful / Not useful" buttons | Privacy-safe feedback, weekly health report, failure patterns become test cases |
| Performance | `ops/loadtest.py` | Latency and throughput, in process or against a deployed URL |
| Tests | `tests/test_ops.py` (36 tests) | Tracing, metrics, retries, breaker, API security, feedback, concurrency |

The Assignment 4 and 5 code (workflow, security, evaluation, and the A5 coordinator actions) is kept as delivered; its tests still pass.

## 2. Deployment architecture

```mermaid
flowchart LR
    U[Claims coordinator<br/>browser] -->|HTTPS| LB[Platform load balancer<br/>TLS, autoscaling]
    X[Other systems / MCP clients] -->|HTTPS + API key| LB
    LB --> UI[UI container<br/>Streamlit :8501]
    LB --> API[API containers x N<br/>gunicorn + Flask :8000]
    UI --> CORE[[Workflow core<br/>LangGraph: 10 nodes, 3 routers<br/>security, tools, guardrails]]
    API --> CORE
    CORE --> KB[(Knowledge base files<br/>checklists, guidance, standards<br/>baked into the image, versioned)]
    CORE -. optional, 10 s timeout,<br/>retries, circuit breaker .-> LLM[Gemini API<br/>narrative summary only]
    UI --> DATA[(/data volume<br/>audit log, feedback, memory profile)]
    API --> DATA
    CORE --> OBS[stdout JSON logs + /metrics]
    OBS --> MON[Log collector and dashboards<br/>alerts]
    DATA --> REP[ops/report.py<br/>weekly health report]
```

| Component | Role | Notes |
|---|---|---|
| UI (Streamlit) | The claims console used by coordinators | Websocket per session, so use session affinity; `/_stcore/health` for probes |
| API (Flask + gunicorn) | Programmatic access and system-to-system use | Stateless; never reads the memory profile; API key required in prod |
| Workflow core | Parse, validate, match, check, build packet | Pure Python, rule-based and deterministic; about 1 ms per claim |
| Knowledge base | Insurer checklists, guidance, standards | Baked into the image, so a rules change is a new, tested, versioned release |
| LLM (optional) | Writes a 3-sentence summary from structured findings | Off the critical path: any failure returns the full rule-based result |
| Data volume | Audit log, feedback log, memory profile | Holds no document text. In production: Postgres for memory, object storage for logs |
| Observability | Logs, traces, metrics | Container platform collects stdout; `/metrics` is scraped |

**Data flow for one check:** request (text) -> size and character validation -> parse and injection scan -> extract -> match shipment -> checklist (exact lookup) -> consistency -> timeline -> questions (if needed) -> packet and guardrail scan -> optional LLM summary (filtered) -> response with `trace_id`. Audit and metrics record counts, hashes and timings, never text.

**Human decisions stay in the UI.** A coordinator can mark a flagged document as reviewed, or confirm or remove a document with another shipment ID (Assignment 5 update). Each is logged by document ID and bundle hash, listed on the claim summary, and counted in `/metrics`. The REST API never accepts these decisions, so an API client cannot clear a hold.

**Entry points:** UI (`:8501`), REST API (`:8000`), MCP server (`:8100`, `mcp_server.py --http`, read-only tools behind OAuth access tokens from Keycloak on `:8180`, realm in `deploy/keycloak/`).

## 3. How to deploy

Environment variables are listed in `.env.example`. With none set, the app runs fully on its rule-based checks.

**A. Locally with Docker (production-like)**
```
cp .env.example .env            # edit CARGOCLAIM_API_KEYS
docker compose up --build       # UI http://localhost:8501   API http://localhost:8000
```

**B. Hugging Face Spaces (free, public URL, uses the Dockerfile)**
1. New Space -> SDK **Docker** -> push this repo.
2. Add these lines at the top of the Space's `README.md`: `sdk: docker` and `app_port: 7860` (inside the `---` front matter).
3. Space settings -> Variables: `PORT=7860` and `CARGOCLAIM_DATA_DIR=/tmp/cargoclaim` (a writable folder; the Space disk is ephemeral). Secrets: `GOOGLE_API_KEY` (optional). The Space serves the UI only; the API needs Render or Cloud Run.

**C. Render (free tier)**: New -> Blueprint -> select the repo; it reads `deploy/render.yaml` and creates the UI and API services. Set `CARGOCLAIM_API_KEYS` in the dashboard.

**D. Google Cloud Run (autoscaling, the scale target)**: `PROJECT=my-project sh deploy/cloudrun.sh`. API keys come from Secret Manager.

**Verify any deployment** (replace `$URL`):
```
curl $URL/healthz                       # {"status":"ok"}   (API service)
curl $URL/readyz                        # ready, LLM breaker state
curl $URL/version                       # app, prompt hash, rules hash, model
curl -X POST $URL/v1/check -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"documents": "--- Bill of Lading (BOL-1) ---\nShipment ID: BL-1. Shipper: A Ltd. Consignee: B Ltd.\nGoods: 5 cartons. Ship date: 2 March 2026."}'
python ops/loadtest.py --url $URL --key $KEY --threads 8 --n 200
```
Note: free tiers sleep when idle and have ephemeral disks, so the first request can be slow and `/data` resets on restart. That is acceptable for a demo; production needs a persistent volume or a database (section 4).

## 4. Scalability and reliability

### 4.1 Measured performance
Measured on an Apple M2 laptop (8 cores, Python 3.12, rule based path, LLM off), with 0 errors across 14,000 requests. Re-run `ops/loadtest.py` on your deployment: numbers depend on the CPU.

| Test | p50 latency | p95 latency | Throughput |
|---|---|---|---|
| Pipeline, 1 process | 1.9 ms | 2.6 ms | 483 req/s |
| Pipeline, 4 processes | 2.1 ms | 3.0 ms | 1,550 req/s |
| API, 1 worker, 1 client | 3.1 ms | 3.8 ms | 322 req/s |
| API, 1 worker, 8 clients | 23 ms | 32 ms | 334 req/s |
| API, 4 workers, 8 clients | 8.3 ms | 16 ms | 852 req/s |

Reading it: a single worker saturates near 330 requests/s end to end, and adding clients to it raises latency (queueing) but not throughput. Adding processes and workers raises throughput almost linearly, so the system scales by adding cores and replicas, not threads. The optional Gemini call (seconds, not milliseconds) dominates latency when it is on, which is why it is bounded and kept off the critical path.

### 4.2 Scaling strategies

| Pressure | Strategy |
|---|---|
| More users | Stateless API: add gunicorn workers (`WEB_CONCURRENCY`) and container replicas behind the load balancer; autoscale on concurrent requests. UI: session affinity (the Cloud Run script sets 40 concurrent sessions per instance; tune it with a load test) |
| More requests | Rate limit per API key (429 + `Retry-After`); identical bundles are served from an LRU cache (`X-Cache: HIT`); the rule-based path costs about 1 ms of CPU |
| Larger data | Hard limits: 200,000 characters and 40 documents per claim, 400 KB request body, checked before parsing. For batch loads, an async job queue (design, not built) |
| Throughput bottleneck | The LLM call. Threads overlap its waiting time (`gthread` workers); it has a timeout and retry budget, and results never depend on it |
| Shared state | The only non-stateless parts are the memory profile and the logs. Today: atomic file writes under a lock. The rate limiter is shared through Redis when `CARGOCLAIM_REDIS_URL` is set (Docker Compose runs a `redis` service): verified 17 Dec 2026 with 4 gunicorn workers and a limit of 10 a minute, where 25 rapid requests gave exactly 10 successes with Redis and 14 without. If Redis is unreachable each process falls back to its own window and `cargoclaim_ratelimit_fallback_total` counts it. The response cache and `/metrics` counters still live in each worker's memory. At more than one instance: Postgres (profile), object storage or a log service (audit), Redis for the cache, and Prometheus multiprocess mode for metrics |

### 4.3 Failures, retries and graceful degradation

| Failure | Behaviour |
|---|---|
| LLM slow or down | 10 s timeout, up to 2 retries with exponential backoff and jitter inside a 20 s budget; client errors (bad key) are not retried; after 5 consecutive failures the circuit breaker opens for 60 s and calls are skipped, then one trial call. Result: the claim check completes without a summary (tested) |
| LLM returns bad text | Output filter withholds it (decision wording, unretrieved citations, too long); checks are unaffected |
| Bad or oversized input | Rejected with a plain message before any parsing; never a stack trace |
| Container crash or hang | Health checks restart it; gunicorn recycles workers (`max_requests`) and kills stuck ones (`timeout`) |
| Deploy or scale-in | Graceful shutdown: in-flight requests finish (`graceful_timeout`) |
| Knowledge base missing or corrupt | `/readyz` returns 503, so the platform stops sending traffic to that instance |
| Traffic spike or abuse | 429 with `Retry-After`; `/metrics` shows `rate_limited` rejections |
| Concurrent writes | Memory profile written atomically (temp file + rename) under a lock; 30 concurrent writers tested with no loss |
| Misconfiguration | In `prod` the API refuses to run without API keys (fail closed) |

The design rule: the decision logic never depends on anything that can fail at runtime. An outage costs a convenience (the summary), not correctness or safety.

## 5. MLOps: how it is maintained

**Version control.** Everything that changes behaviour lives in git: code, the system prompt (`llm.SYSTEM`), checklists and guidance (`data/*.json`), and the evaluation set. `VERSION` and `CHANGELOG.md` record releases. Each run is stamped with the app version, a hash of the prompt, a hash of the knowledge base and the model name (`/version`, audit log, trace line in the UI), so any result or regression can be traced to the exact prompt, rules and data that produced it.

**Change types and their gates**

| Change | Risk | Required before release |
|---|---|---|
| Insurer checklist or guidance text | Wrong requirement shown | Second person reviews the diff (rules-admin role); 57-case eval; changelog entry |
| System prompt change | Summary drifts or breaks guardrails | Re-run red team and the summary filter tests; compare prompt hash; changelog |
| LLM model update (`GEMINI_MODEL`) | Different wording, new failure modes | Pin the version; run eval + red team with the new model on a staging copy; canary |
| Code change | Regression | `pytest` (all tests, both engines), eval gate: zero false "ready", performance budget |
| Dependency update | Behaviour change or vulnerability | Ranges pinned in requirements; weekly Dependabot PRs; CI on Python 3.10 and 3.12; rebuild image |
| New integration (MCP/API client) | Data exposure | Read-only tools; scoped, expiring MCP tokens or API keys; per caller rate limit; every MCP call audited; security tests |

**Pipeline** (`.github/workflows/ci.yml`): pull request -> tests (including the red-team and evaluation cases), a safety gate that fails on any false "ready", a performance budget -> merge to main -> image built and tagged with the commit SHA -> deploy to staging -> smoke test (`/readyz`, one `/v1/check`) -> promote to production.
**Rollback** = redeploy the previous image tag; no data migration is involved.
**Dependencies and integrations:** the LLM is optional and isolated behind `llm.py`; the MCP server is read-only; secrets are only environment variables or the platform secret store.

## 6. Key performance metrics

| Metric | Definition and source | Target | Signal of degradation |
|---|---|---|---|
| Accuracy / quality | Evaluation pass rate on the frozen 57-case set, run in CI and on every release | No drop from last release; false "ready" = 0 (hard gate) | Any false "ready"; pass rate falls; held-out set pass rate falls |
| Latency | p50 / p95 of `cargoclaim_run_latency_ms` and `cargoclaim_api_latency_ms` | p95 <= 500 ms for rule-based checks (measured about 3 to 25 ms); LLM summary p95 under 12 s | p95 doubles week on week; LLM p95 near the timeout |
| Cost | Tokens and USD per claim: `cargoclaim_llm_tokens_total`, `cargoclaim_llm_cost_usd_total`, set prices via env | Set a monthly budget; rule-based path costs no tokens | Tokens per claim rising (prompt growth); cost per claim above budget |
| User satisfaction | Share of "Useful" among ratings (`/v1/feedback`, UI buttons), needs 10 or more ratings | >= 80% | Share drops, or one reason dominates |
| Task success rate | Valid-input rate: checks that reach a decision rather than "please upload" or "rejected" | >= 95% | Falls: users are confused by the upload format |
| Reliability | 5xx rate, `/readyz` failures, breaker state | Availability 99.5%; 5xx under 1% | 5xx above 2% for 5 minutes; breaker open |
| Safety | Guardrail hits, security notices (injection-like text), summaries withheld, and human overrides (confirmed mismatches, reviewed notices) | Guardrail hit rate <= 1%; withheld <= 10%; notices <= 5% | A spike in notices (probing) or withheld summaries (model drift) |

**Tracking over time.** `ops/report.py` turns the audit and feedback logs into this table weekly and marks each signal OK or ALERT; `/metrics` feeds a dashboard (Grafana or the platform's own) for live panels: requests and errors, p50/p95 latency, outcomes, breaker state, tokens and cost, security notices, feedback.

**Alert rules (examples).** Page: 5xx above 2% for 5 minutes; `/readyz` failing; breaker open for over 10 minutes. Ticket: p95 latency above target for a day; withheld rate above 10%; notices above 5%; satisfaction below 80%.

## 7. Observability

| Pillar | What is captured | Never captured |
|---|---|---|
| **Logging** | One JSON line per event on stdout: timestamp, level, `trace_id`, route, outcome, readiness, counts, latency, versions, errors (type only). Audit log: actor, role, insurer, SHA-256 of the input, results; each coordinator decision (notice reviewed, mismatch confirmed, document removed) with the document ID only | Document text, party names, questions, API keys (LLM errors log the exception type only because messages can contain the key URL) |
| **Tracing** | One trace per check: `trace_id`, a span per workflow step (name, ms, ok), plus the Thought / Action / Observation trace shown in the UI; routing decisions (which of the three branches) are visible in the span list | |
| **Monitoring** | `/metrics` in Prometheus format: runs by outcome and readiness, run and step latency histograms, API requests by route and status, cache hits, rate-limited and unauthorized counts, LLM calls, retries, tokens, cost, breaker state, security notices, coordinator reviews, confirmations and removals, guardrail hits, withheld summaries, feedback | |

Debugging path: a user reports a wrong result -> they (or the log) give the `trace_id` -> find the audit line (versions, outcome, counts) and the spans -> reproduce with the same bundle and the versions recorded.

## 8. Continuous improvement loop

```mermaid
flowchart LR
    A[1. Collect<br/>logs, metrics, thumbs] --> B[2. Weekly report<br/>ops/report.py]
    B --> C[3. Find recurring<br/>failure patterns]
    C --> D[4. Reproduce as a new case<br/>eval/cases.json, held-out first]
    D --> E[5. Fix: prompt, rules,<br/>extraction, memory, workflow]
    E --> F[6. CI gate<br/>tests, eval, red team]
    F --> G[7. Staged release,<br/>watch the same metric]
    G --> A
```

| Signal | Where it points | Typical fix |
|---|---|---|
| "It read a document wrongly" | Extraction patterns (the known weak spot: held-out pass rate is 3 of 10) | Add the phrasing to the extractor and the case set; later add an LLM extraction step behind the same checks |
| "It missed a problem" | Rules or checklist gaps | Add or correct a checklist entry or consistency rule; reviewed by a second person |
| "It flagged something that was fine" | Too strict a rule or guardrail | Adjust and re-run the red team to confirm nothing weakens |
| "A request was unclear" | Question wording and guidance text | Rewrite the guidance entry; check citations still pass |
| High share of held claims "confirmed" rather than removed | The shipment-ID rule is too strict, or people are clicking through | Review the confirmed cases; keep every confirmation on the claim summary and in the audit log |
| Many security notices from one source | Probing, or a customer's template that looks like an instruction | Tighten or relax the pattern; keep human review on |
| Summaries withheld | LLM drift or prompt problem | Revise the prompt; re-run summary filter tests |
| Memory not helping | Recurring gaps wrong or stale | Review stored profile; expiry; ask the coordinator to confirm |

**Cadence and ownership.** Weekly: read the report, pick the top pattern, add 3 to 5 cases (a new held-out batch each cycle so the set is not tuned on). Each release: all gates, then watch the target metric for a week. Quarterly: review SLO targets, prompt, model choice and the checklist versions. Owners: engineering for code and tests, a rules admin for checklists, the product owner for the feedback backlog.

## 9. Status and honest limits

| Item | Status |
|---|---|
| Workflow, security, evaluation, tests | Built and passing (including 36 new tests for this assignment) |
| REST API, logging, tracing, metrics, retries, breaker, feedback, report, load test | Built; exercised by tests and by a real HTTP load test on a single-core test machine |
| Dockerfile and compose | Verified 12 Dec 2026 on Docker 28.1.1 (Apple M2): `docker compose up --build` builds the image; the UI passes `/_stcore/health`, the API passes `/readyz` and answers `/v1/check`; containers run as a non-root user with the `/data` volume |
| CI workflow, Render blueprint, Cloud Run script, Hugging Face steps | Written to the platforms' documented formats; not yet run on those platforms. The CI steps were run locally and pass. Deploy once and fix any platform-specific detail |
| LangGraph engine, Streamlit UI, MCP server, notebook | Verified 12 Dec 2026: every UI flow driven headlessly with no errors, MCP lists its 6 tools, the notebook runs top to bottom. On 17 Dec 2026 the desk assistant was switched to MCP and checked live: it discovered the 3 desk tools over MCP and answered through `tools/call`. The same day the OAuth flow (`ops/oauth_demo.py`: dynamic registration, consent, authorization code with PKCE, RS256 token) was run against Keycloak 26.4 for all three roles, locally and in Docker Compose, with all containers healthy. Live Gemini calls (AI reader and desk assistant) were exercised with a free key on 13 Dec 2026; automated tests use test doubles so they need no key |
| Authentication, RBAC, tenant isolation, TLS and encryption at rest | Design (see Assignment 5); TLS comes from the platform; API keys are built |
| Postgres, Redis for the cache, async queue, Grafana dashboards, alert routing | Design for the next scale step; not built (Redis is used for rate limits) |
| Extraction | Rule-based and English only; unfamiliar phrasing fails safe (asks), which is why the held-out rate is low but false "ready" is zero |
