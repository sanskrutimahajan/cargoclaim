# Changelog
Every release records what changed in the prompt, rules (knowledge base) and code, and which tests gated it.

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
