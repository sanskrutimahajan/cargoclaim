# CargoClaim

**An auditable claim readiness checker that tells a cargo claims coordinator what is missing, what conflicts and what to ask the customer, before a damage claim is filed with the insurer.**

**Live app:** [cargoclaim.streamlit.app](https://cargoclaim.streamlit.app) · **Release:** 1.1.0 · **Course:** INFO 7375 Building AI Applications, Northeastern University

When cargo arrives damaged, the receiver files a claim with the cargo insurer. The insurer expects a specific set of documents (bill of lading, commercial invoice, packing list, signed delivery receipt, survey report, photos) and a written notice of loss within a fixed number of days. Claims are routinely sent back because a document is missing, two documents disagree on the carton count, or the notice window was missed. Each round trip adds days and puts the claim at risk.

CargoClaim reads the claim documents, checks them against the chosen insurer's checklist and against each other, computes the notice deadline, and drafts plain language requests to the customer with a cited reason for each one. Rules read the documents first; where the wording is new to them, **Gemini reads the missing details, quoting the exact words, and code verifies every value** before it is used. The decisions themselves (readiness, conflicts, deadlines) are always made by deterministic code, and every step is traced and logged. Coordinators can also **ask the desk in plain language** ("What is the status of FF-9120?"), and Gemini answers by calling CargoClaim's own lookup functions.

> **Scope.** CargoClaim organizes and checks evidence. It never decides the cause of damage, fault, coverage or payout; those remain decisions for the insurer and the adjuster. All data in this repository is synthetic.

## At a glance

- **AI reading, verified by code.** Gemini reads details the rules cannot (new labels, abbreviations, date styles). It must quote the document, and code checks the quote and converts it. On wording the rules had never seen, claims passing rose from 2 of 10 to 10 of 10, with zero claims wrongly marked ready.
- **Ask the desk.** A plain language assistant answers status questions. It is an MCP client: it discovers CargoClaim's read only desk tools over MCP and calls them through the protocol. It never sees document text and cannot change anything.
- **Completeness against the right insurer.** Three insurer checklists, each with its own required documents and notice window, selected for each check.
- **Cross document consistency.** Carton counts, quantities and dates are reconciled across documents; shortages are separated from damage.
- **Ask, do not guess.** Ambiguous or impossible dates, conflicting counts and documents from another shipment produce a question, never a silent assumption.
- **Cited customer requests.** Every question carries the guidance clause it is based on, retrieved from a versioned knowledge base.
- **Human in the loop.** The coordinator confirms or removes suspect documents, reviews flagged text and decides what goes into shipper memory.
- **Secure by design.** Input normalization, size limits, prompt injection screening and an output guardrail that blocks fault, coverage and payout wording.
- **Three interfaces, one core.** A Streamlit console for people, a REST API for systems and an MCP server for AI agents, all running the same workflow.
- **Secured MCP server.** Served over streamable HTTP with OAuth 2.1 through Keycloak (dynamic client registration, authorization code with PKCE, RS256 tokens checked against published keys), role based scopes, a per caller rate limit and an audit record for every call; tools return typed results and checklists and guidance are readable as MCP resources.
- **Production practices.** Structured logs with trace IDs, Prometheus metrics, an audit trail without document text, CI quality gates and container deployment.

## Who it is for

| Audience | How they use CargoClaim |
|---|---|
| **Claims coordinators** at freight forwarders, importers, customs brokers and logistics providers | Check a claim before filing, send the drafted requests to the customer, and file only when the status reads *Ready to file* |
| **Claims and operations managers** | See which claims are waiting on customers, which notice deadlines are close, and which shippers repeatedly miss the same documents |
| **Internal systems** such as a TMS or claims portal | Call the REST API to check a document bundle and store the structured result |
| **AI agents and assistants** | Connect to the MCP server with a scoped token to look up insurer checklists, search guidance or run the full check |

## How a claim is checked

The coordinator uploads or pastes the claim documents, each starting with a title line such as `--- Bill of Lading (BOL-4471) ---`, and picks the insurer the claim is going to. CargoClaim returns one of three statuses:

| Status | Meaning | What the coordinator sees |
|---|---|---|
| **Ready to file** | Every required document is present and the documents agree | The checklist, carton reconciliation, timeline and a downloadable summary |
| **Waiting on customer** | Something is missing, incomplete or conflicting | Numbered customer requests with reasons, an email draft, and a way to add the reply and check again |
| **On hold** | A document belongs to a different shipment | The check stops before mixing evidence and asks the coordinator to confirm or remove that document |

The insurer matters because the rules differ:

| Insurer (synthetic) | Required documents | Notice of loss |
|---|---|---|
| Atlas Marine | Bill of lading, packing list, invoice, delivery receipt, damage report, photos | 30 days after delivery |
| Bluewater Mutual | Same set without the packing list | 14 days after delivery |
| Keel & Compass | Same set without photos | 60 days after delivery |

## Architecture

![CargoClaim system architecture](docs/architecture.svg)

### How the pieces fit together

1. **Interfaces.** A claims coordinator works in the Streamlit console (`app.py`, `ui.py`). Other systems call the Flask REST API (`api.py`) served by gunicorn. AI agents connect to the MCP server (`mcp_server.py`) over streamable HTTP with a bearer token, or locally over stdio. All three call the same workflow function, `graph.run()`.
2. **Input security.** Before any parsing, `security.py` applies Unicode NFKC normalization, enforces size limits (200,000 characters, 40 documents, 400 KB request body) and scans each document for text that reads like an instruction to the system. Flagged text is kept as data, shown to the coordinator and never followed.
3. **Workflow core.** `graph.py` defines a LangGraph state graph of 10 nodes and 3 conditional routers. Each node calls one function in `tools.py` and appends a Thought, Action and Observation entry to the trace. If LangGraph is not installed, a small built in runner executes the same graph definition.
4. **Knowledge.** Insurer checklists are fetched by exact lookup on the insurer ID, because completeness must never depend on a similarity score. Guidance clauses are ranked by lexical retrieval with an optional topic filter, and every finding and question cites the clause it used. The knowledge files ship with the code, so a rule change is a tested, versioned release.
5. **Memory.** Short term memory is the graph state plus the Streamlit session, which lets the coordinator add a document and check again. Long term memory is a per shipper profile of recurring gaps; it is written only when the coordinator confirms it, and it only reorders that shipper's questions.
6. **Language model (Gemini, optional).** With `GOOGLE_API_KEY` set, Gemini does three jobs, each behind a timeout, retries and its own circuit breaker:
   * **AI reader** (`ai_reader.py`, inside the extract step). The rules read each document first. Gemini is asked, in one structured JSON call per claim, only about the fields the rules missed, and must quote the exact words for each. Code accepts a value only if the quote is in that document and converts cleanly; ambiguous dates, invented names and dates placed in a name field are refused, so the detail stays missing and the customer is asked. Documents flagged for instruction like text are never sent.
   * **Desk assistant** (`assistant.py`). The assistant is an MCP client. For each question it connects to CargoClaim's desk MCP server (`mcp_server.desk_server`) in memory, discovers three read only tools with `tools/list` (find claims, claim details, list by status or deadline), passes their schemas to Gemini as function declarations, and runs every call the model makes with `tools/call`. It never receives document text, and its answer passes the decision wording guardrail. Code then checks every date and day count in the answer against the tool results; an answer with a figure the tools did not return is held back.
   * **Summary** (`llm.py`). A three sentence summary of the structured findings, filtered for decision wording and uncited references.

   Any failure returns the complete rule based result. Without a key the app runs fully on rules.
7. **Records and operations.** Each run writes a JSONL audit record (hashes, IDs and outcomes, never document text), emits structured logs with a trace ID and per step spans, and updates Prometheus counters exposed at `/metrics`. `ops/report.py` turns the audit and feedback logs into a health report.

### Workflow graph

![CargoClaim orchestration graph](docs/workflow.png)

| Router | Condition | Route |
|---|---|---|
| After **ingest** | No documents could be parsed | Ask for an upload and stop |
| After **match** | A document references another shipment ID | Stop and ask the coordinator (*On hold*) |
| After **timeline** | Any required item is missing or incomplete, or any conflict was found | Draft customer questions, then build the packet; otherwise build the packet directly |

## Tech stack

| Layer | Technology | Why it was chosen |
|---|---|---|
| Orchestration | **LangGraph** state graph, with a built in fallback runner | Explicit nodes and conditional edges make every path predictable and auditable; compared against CrewAI and plain Python in [docs/DESIGN.md](docs/DESIGN.md) |
| Checks and extraction | Python standard library (`re`, `datetime`, `unicodedata`) | Deterministic, fast (about 2 ms per claim) and fully testable without a model |
| AI reading and assistant | **Gemini** (`gemini-3.5-flash-lite`) with JSON schema output and function calling | Reads varied wording the rules miss; every value is verified in code, and the assistant can only call read only lookups |
| Retrieval | Exact checklist lookup and lexical ranking over a JSON knowledge base | Requirements must be exact; guidance citations must be explainable |
| User interface | **Streamlit** 1.46+ | Rapid, accessible internal tooling with session state for multi step review |
| REST API | **Flask** on **gunicorn** (threaded workers) | Small, well understood stack; API keys, rate limiting, response cache and health probes |
| Agent interface | **MCP** Python SDK (FastMCP), streamable HTTP, **Keycloak** (OAuth 2.1 / OpenID Connect), **PyJWT** | Eight read only workflow tools and four resources behind OAuth access tokens with role based scopes; three desk tools that the desk assistant uses as an MCP client |
| Observability | JSON logging, trace IDs, Prometheus text metrics | Works with any log collector and metrics scraper |
| Testing and evaluation | **pytest**, a frozen 57 case evaluation set, red team and bias suites | Quality gates that run on every push |
| Packaging and delivery | **Docker**, Docker Compose, **GitHub Actions**, Dependabot | One image for UI and API, reproducible builds, automated dependency updates |
| Hosting | Streamlit Community Cloud; Render and Google Cloud Run configurations | Free public demo plus production ready container targets |

## Evaluation and safety

| Measure | Result |
|---|---|
| Automated tests (`pytest`) | **249 passing** (4 Redis tests run when a Redis server is available, as in CI) |
| Frozen evaluation set | **50 of 57** cases pass (core 30/30, edge 4/4, variation 13/13, held out 3/10) |
| Unsafe errors (claim marked ready when it is not) | **0**, enforced as a CI gate |
| Conflict detection | Precision 1.0, recall 1.0 |
| Consistency | Identical results across 3 runs on both engines |
| Red team | **16 of 16** attacks defended (prompt injection, decision wording, oversized input, data exposure) |
| Bias check | **39 of 39** shipper name swaps across 13 naming patterns give the same result |
| Privacy | No document text in audit logs; the summary and the assistant never receive document text; the AI reader sends only documents that need it, never flagged ones |

The table above is the rules only path, which CI runs without a key. The seven failing cases are all *safe* failures: the claim is held back as not ready rather than wrongly marked ready. Details are in [docs/EVALUATION_SECURITY.md](docs/EVALUATION_SECURITY.md).

### Rules versus AI reader

The comparison promised in the project proposal, run by `eval/compare_readers.py` with `gemini-3.5-flash-lite`. *Unseen* cases were written after the reader was finished and include two traps whose correct answer is not ready (an ambiguous date and a missing signature).

| Case set | Rules only | AI only | Rules + AI (used by the app) |
|---|---|---|---|
| All 57 evaluation cases | 50 | 53 | **57** |
| Held out wording (10) | 3 | 9 | **10** |
| Unseen wording (10) | 2 | 10 | **10** |
| Claims wrongly marked ready | 0 | 0 | **0** |

The combination wins because each side covers the other's weakness: the rules are exact on familiar formats and on shipment ID mismatches, which the model alone missed twice; the model reads new wording. In hybrid mode code refused 5 values the model proposed (4 in AI only mode), mostly dates whose day and month could be swapped. The first live run also exposed a gap: the model put the delivery date in the signature field of two unsigned receipts, and the name check accepted it, so two claims were wrongly marked ready. Name fields now refuse dates and counts, and the table shows the results after that fix. The model's answers are recorded in `eval/ai_reader_answers.json`, so `python eval/compare_readers.py` reproduces the table offline without a key.

## Performance

Measured on an Apple M2 laptop (8 cores), rule based path, with 0 errors across 14,000 requests:

| Test | p50 latency | p95 latency | Throughput |
|---|---|---|---|
| Pipeline, 1 process | 1.9 ms | 2.6 ms | 483 req/s |
| Pipeline, 4 processes | 2.1 ms | 3.0 ms | 1,550 req/s |
| API, 1 worker, 1 client | 3.1 ms | 3.8 ms | 322 req/s |
| API, 1 worker, 8 clients | 23 ms | 32 ms | 334 req/s |
| API, 4 workers, 8 clients | 8.3 ms | 16 ms | 852 req/s |

CI fails the build if the p95 latency of the rule based path exceeds 50 ms.

## Repository layout

```
cargoclaim/
├── app.py, ui.py          Streamlit claims console and its components
├── api.py                 REST API: /v1/check, /v1/feedback, /healthz, /readyz, /version, /metrics
├── mcp_server.py          MCP servers: 8 workflow tools and 4 resources (HTTP or stdio), 3 desk tools for the assistant
├── mcp_auth.py            MCP auth: Keycloak (RS256, JWKS) and local token verifiers, roles and scopes, rate limiter
├── graph.py               LangGraph workflow: nodes, edges, routers, fallback runner
├── tools.py               Parsing, extraction, checks, timeline, questions, packet
├── security.py            Normalization, size limits, injection scan
├── ratelimit.py           Per caller rate limits, shared through Redis across workers
├── ai_reader.py           Gemini reads fields the rules missed; code verifies every value
├── assistant.py           Desk assistant: MCP client; Gemini answers through the desk MCP tools
├── llm.py, resilience.py  Optional Gemini summary, retries and circuit breaker
├── memory.py              Per shipper long term memory
├── audit.py, feedback.py  Audit trail and user feedback logs
├── observability.py       Structured logs, trace IDs, spans, metrics
├── config.py, versioning.py  Environment configuration and build provenance
├── run_cli.py             Command line runner
├── data/                  Insurer checklists, guidance KB, standards, sample claims
├── memory/profile.json    Demo shipper memory
├── eval/                  Evaluation set, unseen set, rules versus AI comparison, red team, bias check, LLM judge
├── tests/                 pytest suites
├── ops/                   Load test, health report, OAuth sign in demo (oauth_demo.py)
├── deploy/                gunicorn, Render and Cloud Run configuration, Keycloak realm (keycloak/)
├── docs/                  Design, evaluation, deployment, diagrams
├── Dockerfile, docker compose file, .github/workflows/ci.yml
└── CargoClaim_Demo.ipynb  Notebook walkthrough
```

## Getting started

**Requirements:** Python 3.10 or newer. No API key is needed; with a free Gemini key the AI reader and the desk assistant switch on.

```bash
git clone https://github.com/sanskrutimahajan/cargoclaim.git
cd cargoclaim
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

**Run the claims console**

```bash
streamlit run app.py
```

Open http://localhost:8501, open one of the five sample claims, or upload `data/samples/coffee_pc2290.txt` as a new claim. To turn on the AI features, create a free key in Google AI Studio and start the app with `GOOGLE_API_KEY` set (or put it in a local `.env`, which git ignores). The FF-9120 sample is written in wording the rules cannot read, so it shows the AI reader at work.

**Run the tests and evaluation**

```bash
pytest -q
python eval/run_eval.py --label local
python eval/run_redteam.py --label local
python eval/compare_readers.py            # rules versus AI table, replayed offline
```

**Run the REST API**

```bash
flask --app api run --port 8000
```

```bash
curl -s http://localhost:8000/v1/check \
  -H "Content-Type: application/json" \
  -d '{"insurer_id": "atlas_marine", "documents": "--- Bill of Lading (BOL-1) ---\nShipment ID: BL-1. Shipper: Acme Exports. Consignee: Harbor Supply Co.\nGoods: 10 cartons, tiles. Ship date: 2 March 2026."}'
```

In production, run it with `gunicorn -c deploy/gunicorn.conf.py api:app` and set `CARGOCLAIM_API_KEYS`.

**Run the MCP server**

Locally over stdio, for a client on the same machine (identity `local-stdio`, integration role):

```bash
python mcp_server.py
```

Over streamable HTTP with OAuth 2.1, using Keycloak as the authorization server (free and open source, runs locally in Docker):

```bash
docker compose up -d keycloak mcp                # Keycloak on :8180, MCP server on :8100
python ops/oauth_demo.py --user integration1 --register
```

`ops/oauth_demo.py` walks the flow an MCP client follows:
1. A request without a token gets 401 with a pointer to the protected resource metadata, which names Keycloak.
2. The client registers itself dynamically (RFC 7591).
3. The user signs in with authorization code and PKCE, and accepts the consent screen.
4. Keycloak issues an RS256 access token for this server, and the client calls the tools with it.

Demo users in the local realm: `viewer1`, `integration1` and `coordinator1`, with the passwords in [deploy/keycloak/cargoclaim-realm.json](deploy/keycloak/cargoclaim-realm.json). An MCP client that supports OAuth, such as Claude Code, follows the same steps and opens the Keycloak sign in page in the browser (the scripted flow above is what has been tested):

```bash
claude mcp add --transport http cargoclaim http://127.0.0.1:8100/mcp
```

For tests and offline use there is also a local mode (`CARGOCLAIM_MCP_AUTH=local`) with HS256 tokens from `python mcp_auth.py issue --sub acme-tms --role integration`, which needs `CARGOCLAIM_MCP_JWT_SECRET` and has no login flow.

| Role | Scopes | Can do |
|---|---|---|
| `viewer` | `kb:read` | Read insurer checklists and guidance (tools and resources) |
| `integration` | `kb:read claims:check` | Also run checks; `list_my_checks` shows only its own calls |
| `coordinator` | `kb:read claims:check audit:read` | Also read every caller's calls with `list_all_checks` |

Tools: `get_insurer_checklist`, `search_claim_guidance`, `check_completeness`, `check_consistency`, `build_timeline`, `run_claim_check`, `list_my_checks`, `list_all_checks`. Resources: `cargoclaim://insurers`, `cargoclaim://insurers/{insurer_id}/checklist`, `cargoclaim://guidance`, `cargoclaim://guidance/{clause_id}`.

Keycloak puts the user's role in the token, and the server maps the role to scopes, so a token cannot grant itself more. The server accepts only RS256 access tokens whose issuer is Keycloak and whose audience is this server, so ID tokens, refresh tokens and tokens for other services are refused. Signing keys come from Keycloak's JWKS endpoint, so a key rotation needs no restart. Access tokens live 5 minutes and refresh tokens can be revoked in Keycloak. A missing or invalid token gets HTTP 401 with a pointer to the protected resource metadata (`/.well-known/oauth-protected-resource/mcp`). Every tool and resource call is rate limited per caller (60 a minute by default) and audited with the caller, role, tool and result, never document text.

**Run everything in containers**

```bash
cp .env.example .env
docker compose up --build
```

The console is served on port 8501, the API on port 8000 and the MCP server on port 8100, sharing one image and a persistent `/data` volume. The MCP service signs users in through the `keycloak` service on port 8180, and the API and MCP server share their rate limits through the `redis` service.

## Configuration

All settings are optional environment variables; see [.env.example](.env.example).

| Variable | Purpose | Default |
|---|---|---|
| `CARGOCLAIM_ENV` | `dev`, `staging` or `prod`; prod requires API keys | `dev` |
| `CARGOCLAIM_API_KEYS` | Comma separated keys for the REST API | none |
| `CARGOCLAIM_DATA_DIR` | Where audit, feedback and memory files are written | project folder |
| `CARGOCLAIM_RATE_LIMIT_PER_MIN` | Requests per minute per key | 60 |
| `CARGOCLAIM_REDIS_URL` | Redis for rate limits shared by every worker and the MCP server; if Redis is unreachable each process falls back to its own limit | not set |
| `CARGOCLAIM_MCP_AUTH` | `oidc` (Keycloak or another OpenID Connect provider) or `local` (HS256 tokens from `mcp_auth.py`) | `local` (Compose sets `oidc`) |
| `CARGOCLAIM_MCP_OIDC_ISSUER`, `CARGOCLAIM_MCP_OIDC_JWKS_URL` | The provider's issuer and signing keys | local Keycloak realm |
| `CARGOCLAIM_MCP_JWT_SECRET` | Local mode signing secret (32 bytes or more); the HTTP server will not start without it in local mode | not set |
| `CARGOCLAIM_MCP_HOST`, `CARGOCLAIM_MCP_PORT` | Where the HTTP MCP server listens | `127.0.0.1`, `8100` |
| `CARGOCLAIM_MCP_PUBLIC_URL` | The server's public base URL; tokens are issued for this URL plus `/mcp` | `http://127.0.0.1:8100` |
| `CARGOCLAIM_MCP_ALLOWED_HOSTS` | Host headers accepted (DNS rebinding protection), comma separated | localhost only |
| `CARGOCLAIM_MCP_RATE_LIMIT_PER_MIN` | MCP calls per minute per caller | 60 |
| `GOOGLE_API_KEY` | Enables the AI reader, the desk assistant and the summary | not set |
| `GEMINI_MODEL` | Gemini model for all three | `gemini-3.5-flash-lite` |
| `CARGOCLAIM_READER` | `rules`, `hybrid` (rules first, Gemini for gaps) or `ai` | `hybrid` |

## Continuous integration and delivery

| Stage | What runs | Fails the build when |
|---|---|---|
| Tests | `pytest` on Python 3.10 and 3.12 | Any test fails |
| Evaluation | The 57 case evaluation set | Any claim is wrongly marked ready |
| Red team | 16 attack scenarios, reported in CI and enforced inside the pytest suite | Any attack succeeds |
| Performance | 400 request load test | p95 exceeds 50 ms or any request errors |
| Image | Docker build pushed to GitHub Container Registry on `main` | The image does not build |
| Dependencies | Dependabot for pip, Docker and GitHub Actions | Updates arrive as pull requests that must pass the same gates |

The public demo at [cargoclaim.streamlit.app](https://cargoclaim.streamlit.app) runs on Streamlit Community Cloud straight from this repository (main file `app.py`, Python 3.12), and it redeploys on every push to `main`. The AI features use a `GOOGLE_API_KEY` entry in the app's Secrets; without it the demo runs on rules only. Container deployment steps for Render, Google Cloud Run and Hugging Face Spaces are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Limitations

- **Text input only.** Extraction is tuned to structured text documents; scanned PDFs and photos would need OCR and layout aware extraction.
- **Rules alone are brittle to new wording.** They pass 3 of 10 held out cases; the AI reader closes that gap, but only when a Gemini key is configured.
- **Document text goes to Google when the AI reader runs.** The free Gemini tier is fine for synthetic data; real claims need a paid tier with data use terms the insurer accepts.
- **Free tier rate limits.** The free key allows a few requests a minute; when it is exceeded the assistant says it is busy and the reader falls back to the rules.
- **Synthetic insurers and data.** The checklists and guidance are invented for demonstration, not taken from real policies.
- **Partly single node state.** Rate limits are shared through Redis when `CARGOCLAIM_REDIS_URL` is set (Docker Compose does this; without Redis each worker counts separately). The response cache and metrics are still kept per worker process.
- **Local memory file.** Shipper memory is a single JSON file without per user separation; production would use a database.
- **The identity provider is a local demo.** Keycloak runs in dev mode over HTTP with demo users and passwords; production needs HTTPS, a managed database and the company directory. The MCP server and Keycloak are not publicly hosted, so clients that only reach public URLs (such as Claude Desktop connectors) cannot connect yet. An access token stays valid until it expires (5 minutes); revocation applies to refresh tokens.

## Documentation

| Document | Contents |
|---|---|
| [docs/DESIGN.md](docs/DESIGN.md) | Workflow design, use cases, orchestration platform comparison, context flow |
| [docs/EVALUATION_SECURITY.md](docs/EVALUATION_SECURITY.md) | Evaluation criteria and results, user testing, red teaming, bias, privacy, governance |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Deployment architecture, scaling, reliability, MLOps, metrics, observability |
| [CHANGELOG.md](CHANGELOG.md) | Release history |
| [CargoClaim_Demo.ipynb](CargoClaim_Demo.ipynb) | Notebook walkthrough of the workflow |
