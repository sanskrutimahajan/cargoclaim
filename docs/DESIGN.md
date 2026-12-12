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
| **LLM prompt** (optional) | `packet` node, only if the guardrail scan is clean | gets the packet, findings and questions (with KB citations) and is told to cite KB ids and never state fault, coverage, or payout |
| **MCP** | `mcp_server.py` exposes 6 tools, including `search_claim_guidance` (RAG) and `run_claim_check` (full graph) | any MCP client |
