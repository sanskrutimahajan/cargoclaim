# CargoClaim: workflow, platform choice, and limitations

CargoClaim checks a cargo-damage claim bundle against an insurer's checklist and assembles a review packet.
It organizes and checks evidence only. It never decides fault, coverage, or payout.

## 1. Workflow diagram

![CargoClaim workflow](workflow.png)

The graph is defined once in `graph.py` (`NODES`, `EDGES`, `CONDITIONAL`) and can run on either LangGraph or a small built-in runner.
It has 10 nodes and 3 conditional routers:

| Router | Condition | Route |
|---|---|---|
| after `ingest` | no documents parsed | `ask_no_docs` → END (`response_only`) |
| after `match` | a document references a different shipment ID than the bill of lading | `flag_and_ask` → END (`asked_user`) |
| after `timeline` | any checklist item missing/incomplete, or any conflict finding | `questions` → `packet`; otherwise straight to `packet` |

Each node makes one tool call and appends a Thought / Action / Observation entry to `state["trace"]`.
The "How it was checked" tab in the UI shows this trace.

Mermaid version (paste into mermaid.live to edit):

```mermaid
flowchart TD
    S([START]) --> ingest{1. ingest}
    ingest -- no documents --> nodocs[ask_no_docs<br/>response_only]
    ingest -- docs found --> extract[2. extract]
    extract --> match{3. match}
    match -- shipment ID mismatch --> flag[flag_and_ask<br/>asked_user]
    match -- all IDs match --> comp[4. completeness<br/>retrieve_checklist + check]
    comp --> cons[5. consistency<br/>+ retrieve rule]
    cons --> tl{6. timeline}
    tl -- issues found --> q[7. questions<br/>+ retrieve citations]
    tl -- no issues --> pkt
    q --> pkt[8. packet<br/>assemble + guardrail_scan]
    pkt --> E([END])
    nodocs --> E
    flag --> E
```

## 2. Mapping the workflow to use cases

| Use case (UI) | Path through the graph | Verified with sample | Result |
|---|---|---|---|
| **UC1: Check a claim bundle** (Check claim button) | ingest → extract → match → completeness → consistency → timeline → questions → packet | `bl4471_incomplete.txt` | `not ready`; packing list, damage report, and photos flagged; the informal email is rejected as a damage report [KB-C05]; 3 questions |
| | same path, skips `questions` | `bl4471_complete.txt` | `ready for coordinator review`; 50 = 46 good + 4 damaged |
| | same path, shortage detection in `consistency` | `shortage_gl7788.txt` | `is_shortage: true`; 30 = 25 + 2 + 3 lost |
| **UC2: Add a document later and re-check** (Questions for customer → "Received a reply? Add the new document and check again") | short-term memory keeps the bundle in `st.session_state`; the whole graph re-runs on the larger bundle, so a missing item can flip to present | incomplete bundle + packing list PL-5520 appended | questions drop from 3 to 2 (only the damage report and photos are still asked for) |
| **UC3: Get a review packet or a blocking question** | `packet` node (normal), or an early exit through `flag_and_ask` / `ask_no_docs` | `bl4471_wrong_shipment.txt`, empty input | wrong shipment: blocked, asks about POD-7781 (BL-9999); empty: asks for upload |
| Long-term memory (sidebar) | `ingest` loads `memory/profile.json`; `questions` puts recurring gaps first | profile has Acme Exports → packing_list | the packing-list question is listed first |
| External agent use (MCP) | `mcp_server.py` exposes the same tools plus `run_claim_check` (full graph) | — | any MCP client can call the workflow |

## 3. Orchestration platform evaluation

We compared three options for running a multi-step workflow with conditional routing.

| Criterion | **LangGraph** (chosen) | **CrewAI** | **Plain Python / no framework** |
|---|---|---|---|
| Model | Explicit state graph: typed state, nodes, edges, conditional edges | Role-based agents ("crew") with tasks; the LLM decides much of the flow | Hand-written function calls and if-statements |
| Deterministic conditional routing | First-class (`add_conditional_edges`) | Possible (Flows), but the main pattern is LLM-driven delegation | Yes, but you build it yourself |
| Works without an LLM | Yes; nodes are plain functions | Mostly no; agents expect an LLM | Yes |
| State and memory | Typed shared state with reducers (we use `operator.add` for the trace); checkpointers for persistence | Per-agent memory | Manual |
| Traceability | Every node transition is explicit; LangSmith integration available | Trace of agent conversations; harder to audit | Only what you log |
| Human-in-the-loop | Built in (interrupts / checkpoints) | Supported | Manual |
| Fit for claims (auditable, ask-don't-guess) | High: the path for each claim is predictable and reviewable | Lower: free-form agent delegation is harder to explain to an auditor | Medium: works, but there is no standard structure to show reviewers |
| Learning curve / dependencies | Medium; one extra package | Medium; pulls in LLM tooling | None |

**Decision: LangGraph.**
CargoClaim's value comes from predictable, auditable checks: the same bundle must always produce the same missing-items list, and the system must stop and ask when a document belongs to another shipment.
LangGraph's explicit nodes and conditional edges give us that, and the graph maps one-to-one to the diagram above.
CrewAI is better suited to open-ended tasks where several LLM "roles" collaborate. Here that would add nondeterminism where we least want it.
Plain Python would work, but it gives no standard graph abstraction, state reducers, or path to checkpoints and human-in-the-loop.

**Engineering note:** `graph.py` defines the graph as data (`NODES` / `EDGES` / `CONDITIONAL`).
`_build_langgraph()` compiles that into a LangGraph `StateGraph`.
If `langgraph` is not installed, `_run_simple()` runs the same definition, so the demo still works.
The UI header shows which engine ran (`graph.engine_name()`).
Install `langgraph` before the demo so it reads "LangGraph".

## 4. Key challenges and limitations

**Challenges we hit**
- **Ask, don't guess.** The hardest design point was knowing when to stop. A document with another shipment ID could be a typo or the wrong file. We chose to block and ask (`flag_and_ask`) rather than mix evidence from two shipments.
- **Informal vs. formal evidence.** A consignee email that mentions water damage is evidence of something, but it does not satisfy the formal damage report requirement. We record it on the timeline as `unverified` and say so in the completeness note (KB-C05).
- **Quantity reconciliation.** "Damaged" and "lost" mean different things for a claim. Shipped = good + damaged + lost has to hold, and only lost cartons count as a shortage.
- **Staying out of decisions.** A regex guardrail scans the packet for cause, fault, coverage, and payout phrases. The optional LLM summary only runs if the scan is clean.

**Limitations (stated honestly)**
1. **Rule-based extraction is brittle.** `extract_fields()` uses regexes tuned to our synthetic sample format (`--- Type (ID) ---` headers, "Shipment ID:", "50 cartons"). Real PDFs, scans, or other wording would need OCR plus LLM or layout-model extraction.
2. **Retrieval is lexical (TF-IDF), not embeddings.** We use two kinds of knowledge access on purpose. The insurer checklist is an exact lookup by insurer ID, because completeness must not depend on similarity scores. Guidance (`data/guidance_kb.json`, 11 synthetic clauses) is retrieved with `tools.retrieve()`, a TF-IDF ranker with an optional topic filter, and every question and finding cites the clause it rests on. TF-IDF misses synonyms that share no words with the KB; embeddings with a vector store (e.g., Chroma) are the production upgrade.
3. **Three synthetic insurers.** Atlas Marine (6 documents, 30-day notice), Bluewater Mutual (no packing list, 14-day notice) and Keel & Compass (no photos, 60-day notice) each have their own checklist, looked up by ID in `tools.CHECKLISTS`. The same bundle gives different results per insurer, and an unknown ID is rejected. The checklists are invented for the demo, not taken from real policies.
4. **Memory is a local file.** Recurring gaps are stored per shipper and only applied to that shipper's claims, and they are written only when the coordinator confirms them in the UI. The profile is a single local JSON file with no separation between users.
5. **The LLM path is optional and untested.** `llm.py` (Gemini) only runs if `GOOGLE_API_KEY` is set, and it has not been exercised in our test environment. The core pipeline makes no LLM calls.
6. **The guardrail is a pattern list.** A5 widened it to common paraphrases and now also scans any LLM summary, masking party names first. A new paraphrase can still get past it; an LLM-based or classifier check would be stronger.
7. **Synthetic data.** A5 added a frozen 57-case eval set (incl. 10 held-out wordings), 16 red-team attacks and a name-swap bias check: 120 automated tests in all (see `docs/EVALUATION_SECURITY.md`). There is still no evaluation on real claims.
8. **MCP SDK version is pinned.** The server uses FastMCP from the MCP Python SDK 1.x (`mcp<2`). SDK 2.x renamed this API, so moving to it needs a small port.

## 5. How context flows: prompt, RAG, memory, tools

| Context | Where it enters | Where it is used |
|---|---|---|
| **Uploaded documents** | `ingest` parses them into `state["docs"]` | every later node |
| **Insurer checklist** (exact lookup) | `completeness` → `retrieve_checklist(insurer_id)` | missing/incomplete status, notice-of-loss deadline |
| **Guidance KB** (RAG, `retrieve()`) | `consistency` cites the rule behind each finding; `questions` / `flag_and_ask` cite the clause behind each question | UI "Why we ask" / "Why this matters" captions, `packet.guidance_cited`, LLM prompt |
| **Long-term memory** (`memory/profile.json`) | `ingest` loads it | `questions` puts this shipper's recurring gaps first; coordinator-confirmed gaps are written back from the UI |
| **Short-term memory** (graph state + `st.session_state`) | carried between nodes; the bundle persists across UI reruns | "add a document later" re-runs the graph on the larger bundle |
| **AI reader** (Gemini, optional) | `extract` node, after the rules | only the fields the rules missed, from documents with no unreviewed instruction-like text; every value is verified in code before it enters `docs[].fields` |
| **LLM prompt** (optional) | `packet` node, only if the guardrail scan is clean | gets the packet, findings and questions (with KB citations) and is told to cite KB ids and never state fault, coverage, or payout |
| **MCP** | `mcp_server.py` exposes 8 tools, including `search_claim_guidance` (RAG) and `run_claim_check` (full graph), and 4 resources, behind bearer tokens and scopes; `desk_server()` exposes 3 desk tools | any MCP client with a token; the desk assistant (MCP client) |

## 6. Decision record: the AI reader (rules first, model second, code verifies)

**Context.** The A1 proposal argued that reading messy, varied documents is what a language model does well, and promised a rules versus ML comparison on it. The rule-based extractor is exact on the formats it knows but fails on new wording: on 10 cases reworded after it was finished, it passed only the 2 trap cases where "not ready" is the right answer.

**Decision.** `ai_reader.py` adds a reading step inside `extract`. The rules run first. Gemini is asked only about the fields the rules missed, in one call per claim, with a JSON response schema. For each field it must quote the exact words from the document. Code then accepts a value only if (1) the quoted words appear in that document, (2) code can convert them (one number; a date with a month name, or a numeric date whose day and month cannot be swapped; a shipment number pattern; a name), and (3) they contain no instruction-like text. Accepted values are marked `field_sources = ai` and shown with the quoted words in the UI.

**Alternatives considered.**
* *Model reads everything and decides readiness.* Rejected: an invented value could make a claim look ready, which is the one unsafe error. The model also cannot be trusted with arithmetic or deadlines.
* *Model returns converted values (ISO dates, integers).* Rejected: a value that is not in the text cannot be checked. Quoting, then converting in code, makes every value traceable to the page.
* *More regular expressions.* Each new wording needs a new pattern, and the held-out results show the gap stays open.
* *A trained classifier or NER model.* No labelled real claims exist to train it on.

**Consequences.** Readiness, conflicts, deadlines and guardrails are unchanged and stay in code. Without a key, or when the model fails, the result is exactly the rules result (a circuit breaker and retries guard the call). The model sees only documents that need it, never a flagged one. Claim text is sent to Google when the reader runs, so production use needs a paid tier with data use terms the insurer accepts. The comparison is reproducible offline from recorded answers (`eval/compare_readers.py`).

**Result.** On the 57 evaluation cases the rules pass 50, the model alone 53 and the combination 57; on held out wording 3, 9 and 10 of 10; on unseen wording 2, 10 and 10 of 10. No mode marks a claim ready wrongly after one fix: the first live run showed the model placing a delivery date in the signature field of two unsigned receipts, which the name check accepted. Name fields now refuse dates and counts. The model alone also missed two shipment ID mismatches the rules catch, which is why the app uses the combination.

## 7. Decision record: the desk assistant (an MCP client over read only tools)

**Context.** Coordinators ask simple questions all day ("what is the status of FF-9120?", "what is due this week?"). The answers already exist in the check results.

**Decision.** A round button in the bottom right corner of every page opens a chat panel. Gemini answers by calling three read only tools over the desk's check results (`find_claims`, `get_claim_details`, `list_claims`), for at most four rounds per question. The assistant reaches these tools as an MCP client: for each question it builds a desk MCP server over that session's desk snapshot, connects to it in memory, discovers the tools with `tools/list`, turns their JSON schemas into Gemini function declarations, and runs each call with `tools/call`. Only listed tools and declared arguments get through, and the server validates argument types. Days left are computed in code and passed in. The answer passes the same fault, coverage and payment guardrail as the rest of the product, and the claims it looked at are shown as its sources.

**Alternatives considered.** *Give the model the documents and let it answer:* it could be instructed by text inside a customer document, and it would recompute what the checks already decided. *A fixed set of canned questions:* no language model needed, but it cannot handle how people actually phrase questions. *Retrieval over documents:* adds an index and still risks answers that disagree with the checks. *Plain Python function calls instead of MCP:* simpler, but the tools would be private to the assistant; through MCP the assistant uses the same protocol and annotations (read only) as any outside agent. *A hosted MCP server over HTTP:* would need a second service and would send claim data over the network; the in memory connection keeps it in the process.

**Fact check (added 17 Dec 2026).** In a live test the model was asked why an on hold claim was on hold. That claim has no deadline, and the model invented one ("2026-05-15, 37 days left"). Two fixes followed. On hold claims now carry a `deadline_note` that says why there is no date. After every answer, code extracts each date (ISO, "18 April 2026", "April 18") and each day count, and checks it against the tool results, the tool arguments, the question and today's date. An answer with any figure not found there is withheld with status `unverified`, and the coordinator is told to open the claim. This follows the rule that numbers come from code, never from the model. A prompt instruction alone was not enough, because the rule was already in the prompt when the model invented the date.

**Consequences.** The model never sees document text, cannot change anything, and cannot disagree with the checks because the checks are its only source. A shipment number shared by several claims is answered for each one rather than guessed. On the free tier a burst of questions hits the rate limit; the assistant then says it is busy, without tripping its circuit breaker.

## 8. Decision record: securing the MCP server (HTTP, OAuth, scopes, audit)

**Context.** The first MCP server ran only over stdio with no authentication: anyone who could start it could call every tool, only `run_claim_check` was audited, there was no rate limit (unlike the REST API), results were untyped, and checklists and guidance were reachable only through tools. That is fine for one local user, but an agent on another machine cannot use it safely. A first fix used HS256 tokens from CargoClaim's own command line issuer; it had no login flow, anyone holding the shared secret could mint any token, keys could not rotate and tokens could not be revoked. This record describes the replacement.

**Decision.**
* **Transport.** Streamable HTTP (`python mcp_server.py --http`, path `/mcp`), the MCP transport for remote servers. Stdio stays for local clients.
* **Authorization server.** Keycloak 26 (open source, free, runs in Docker Compose) with a versioned realm file (`deploy/keycloak/cargoclaim-realm.json`): realm roles `viewer`, `integration` and `coordinator`, the scopes as client scopes, an audience mapper that issues access tokens for this server, a pre registered public client with PKCE (S256) required, and anonymous dynamic client registration limited to localhost redirect URIs with a consent screen. Access tokens live 5 minutes; refresh tokens are revoked on use and can be revoked by an administrator.
* **Resource server.** The MCP server is an OAuth 2.1 protected resource. A missing or bad token gets 401 with a pointer to the protected resource metadata (RFC 9728), which names Keycloak as the authorization server. The verifier pins RS256, fetches Keycloak's public keys from its JWKS endpoint (cached; a new key ID triggers a refetch, so keys rotate without a restart) and requires issuer, audience (this server), expiry, issued at and subject. ID tokens (audience is the client), refresh tokens (another algorithm) and local tokens are refused. The server refuses to start if it cannot load the provider's keys.
* **Permissions.** Three roles map to scopes: `viewer` (kb:read), `integration` (kb:read, claims:check) and `coordinator` (adds audit:read). The role comes from the token; the scopes come from the server's role table, capped by the scopes the token carries, so a token cannot grant itself more. A user with several roles acts with the strongest. Every tool and resource checks its scope inside the server. `list_my_checks` returns only the caller's own records; `list_all_checks` needs audit:read. A local stdio client gets the integration role, never audit:read.
* **Abuse limits.** A sliding one minute rate limit per caller (60 by default), request bodies capped at 400 KB, the existing input size limits and `k` clamped to 1 to 10.
* **Audit.** Every tool and resource call writes a record with the stable user id, username, OAuth client, role, tool and result (ok, denied_scope, rate_limited or error), and only a hash of any document text.
* **Typed results and resources.** Tools declare output schemas, so clients receive validated structured content. Insurer checklists and guidance clauses are MCP resources addressed by URI.
* **Local mode.** `CARGOCLAIM_MCP_AUTH=local` keeps the HS256 issuer for tests and offline use; it needs a 32 byte secret and is never the Compose default.

**Alternatives considered.** *Auth0 or another hosted provider:* the same protocol with less to run, but it needs an outside account; the verifier would only change its issuer and JWKS URL. *Keep the self issued HS256 tokens:* no login, a shared secret that can mint anything, no rotation or revocation. *Static API keys like the REST API:* no identity, no expiry and no scopes. *Token introspection on every call instead of JWKS:* revokes access tokens instantly but adds a network call per request and makes Keycloak a hard dependency of every tool call; short lived tokens give most of the benefit. *Roles as scopes chosen by the client:* the client could ask for scopes the user should not have; mapping roles on the server keeps the decision in one place.

**Consequences.** Outside agents sign in as a real user through a standard OAuth flow and act with least privilege and a full audit trail. `ops/oauth_demo.py` runs the full flow against Keycloak (discovery, dynamic registration, consent, authorization code with PKCE, token exchange, tool calls) and was run live for all three roles, in the local process and in Docker Compose. Offline tests cover the verifier with generated RSA keys: wrong audience, issuer, key or key ID, algorithm confusion, unsigned tokens, local tokens in oidc mode, role mapping and failing closed without keys. Limits: Keycloak runs in dev mode over HTTP with demo users; an access token stays valid until it expires (5 minutes); nothing is publicly hosted, so clients that only reach public URLs cannot connect. The per caller rate limit is shared through Redis (see `ratelimit.py`); without Redis each process keeps its own count.
