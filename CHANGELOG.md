# Changelog
Every release records what changed in the prompt, rules (knowledge base) and code, and which tests gated it.

## Unreleased
Code only (prompt and knowledge base unchanged). Gated by 249 tests, red team 16/16.
- The desk assistant is now an MCP client. It connects in memory to a new desk MCP server (`mcp_server.desk_server`), discovers its three read-only tools with `tools/list` and runs every model call through `tools/call`. The Gemini function declarations are built from the MCP tool schemas.
- All MCP tools carry the `readOnlyHint` annotation. Three new tests cover the MCP layer.
- **Secured MCP server.** Streamable HTTP transport (`mcp_server.py --http`) with JWT bearer auth (resource server side of the MCP authorization spec): HS256 JWTs from `mcp_auth.py issue`, bound to the server URL, at most a day long, refused without a 32 byte secret. Roles viewer, integration and coordinator map to scopes checked on every tool and resource.
- Every MCP tool and resource call is audited (caller, role, tool, result) and rate limited per caller. New tools `list_my_checks` (own records only) and `list_all_checks` (audit:read).
- Tools declare output schemas; insurer checklists and guidance clauses are MCP resources. `run_claim_check` fields that did not run are null.
- Docker Compose gains an `mcp` service on port 8100. Requirements: `mcp>=1.30`, `PyJWT`.
- 13 new tests start the real HTTP server and a stdio subprocess.
- **OAuth 2.1 with Keycloak.** Docker Compose runs Keycloak 26.4 with a versioned realm (roles, scopes, audience mapper, PKCE client, dynamic client registration with consent). The MCP server (`CARGOCLAIM_MCP_AUTH=oidc`) validates RS256 access tokens against Keycloak's JWKS (pinned algorithm, issuer, audience, 5 minute lifetime) and maps realm roles to scopes. Audit records name the user and the OAuth client. `ops/oauth_demo.py` runs the full sign in flow. The HS256 issuer stays as local mode. 13 new offline tests.
- **Desk assistant fact check.** Fixes the invented deadline for an on hold claim seen in a live test: on hold claims carry a `deadline_note`, and code checks every date and day count in an answer against the tool results, arguments, question and today's date; an answer with any other figure is withheld (status `unverified`). Regression tests replay the bad answer and the two good live answers.
- **Shared rate limiter** (`ratelimit.py`): the REST API and the MCP server count per caller in Redis (atomic Lua sliding window on Redis time, hashed keys) when `CARGOCLAIM_REDIS_URL` is set, and fall back to the in-process window if Redis is down. Docker Compose adds a `redis` service; CI runs Redis for the tests. With 4 API workers and a limit of 10, 25 requests gave 10 successes (14 without Redis). 249 tests passing.

## 1.1.0
AI features (Gemini, optional, all off without `GOOGLE_API_KEY`). Gated by 211 tests; eval 50/57 rules only with zero false "ready"; rules versus AI comparison recorded.
- **AI reader** (`ai_reader.py`): Gemini reads fields the rules missed and must quote the document; code verifies and converts every value. Rules + AI pass 57/57, held out 10/10, unseen 10/10, zero false "ready". The first live run found the model filling a signature with a date; name fields now refuse dates and counts.
- **Desk assistant** (`assistant.py`): round button at the bottom right of every page; Gemini answers questions by calling three read-only lookup tools; never sees document text; guardrail on the answer; rate limits reported as busy.
- New unseen evaluation set (`eval/cases_unseen.json`) and comparison script (`eval/compare_readers.py`) with recorded answers for offline replay.
- UI: AI ON/OFF marker in the rail, "AI reader" tab on each claim, comparison table on Reports, new sample claim FF-9120.
- Desk rows no longer call the summary model (status only), to save quota. Default model `gemini-3.5-flash-lite` (2.0 and 2.5 Flash are retired for new keys); the API key travels in a header.

## 1.0.1
Code only (prompt and knowledge base unchanged). Gated by 163 tests, eval 50/57 with zero false "ready", red team 16/16.
- A date that does not exist (e.g. "31 February 2026") crashed the whole check; it is now asked about, like an ambiguous date.
- The 40-document limit is counted with the same pattern the parser uses, so headers split across lines cannot bypass it.
- MCP `run_claim_check` no longer reads the coordinator's memory profile.
- `/v1/check` returns 400 (not 500) for a non-string `insurer_id`; Streamlit no longer shows stack traces to users.
- Deploy: gunicorn defaults to 2 workers (cpu_count() inside containers reports host cores); Cloud Run API allows unauthenticated
  traffic so the app's own API-key check applies. Docs: per-worker state stated honestly; Docker Compose run verified.
- Tests: `tests/test_review_fixes.py`; the LLM test double now also works when `GOOGLE_API_KEY` is set but empty.

## 1.0.0
- Built on the updated A5 code (coordinator actions: mark a flagged document reviewed, confirm or remove a mismatched document). Those decisions are now in the audit log, `/metrics` and the ops report; the API cannot make them.
- Deployment (A6): Dockerfile, compose, CI, REST API (/v1/check, /v1/feedback, probes, /metrics), structured logs, tracing, metrics, LLM retries + circuit breaker, feedback loop, ops report, load test.
- A5: evaluation (57 cases), red team (16 attacks), RBAC design, bias and privacy tests.
- A4: LangGraph workflow, MCP server, UI.
