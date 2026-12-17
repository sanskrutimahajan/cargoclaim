"""CargoClaim: claims console for cargo-claims coordinators. Run:  streamlit run app.py"""
import json, re, time
from datetime import date, datetime
from html import escape
from pathlib import Path
import streamlit as st
import ai_reader, assistant, audit, config, feedback, graph, memory, security, tools, ui, versioning

st.set_page_config(page_title="CargoClaim", page_icon="📦", layout="wide", initial_sidebar_state="collapsed")
st.markdown(ui.CSS, unsafe_allow_html=True)
H = lambda html: st.markdown(html, unsafe_allow_html=True)

memory.seed_profile()
SAMPLE_DIR = Path(__file__).parent / "data" / "samples"
EXAMPLES = ["bl4471_incomplete", "bl4471_complete", "bl4471_wrong_shipment", "shortage_gl7788", "glassworks_ff9120"]
INSURERS = {i: tools.load_checklist(i)["insurer_name"].replace("SYNTHETIC", "demo") for i in tools.CHECKLISTS}
AS_OF = date.today().isoformat() if config.AS_OF == "today" else config.AS_OF
NAME = lambda t: tools.DOC_NAMES.get(t, t.replace("_", " ")).capitalize()

def and_list(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

def status_of(out):
    """(tone, label) for a finished check."""
    if not out: return "idle", "Not checked"
    if out["outcome"] == "asked_user": return "bad", "On hold"
    if out["outcome"] == "response_only": return "bad", "Not checked"
    if out.get("packet", {}).get("claim_readiness", "").startswith("ready"): return "ok", "Ready to file"
    open_notes = {n["note"] for n in out.get("security_notices", []) if n["kind"] == "instruction_like_text" and not n.get("reviewed")}
    if open_notes and set(out.get("packet", {}).get("unresolved_issues", [])) <= open_notes:
        return "warn", "Needs review"                              # only the coordinator's own review is pending
    return "warn", "Waiting on customer"

# ---------------- state + actions (callbacks run before the page redraws) ----------------
ss = st.session_state
ss.setdefault("claim", ""); ss.setdefault("ver", 0); ss.setdefault("out", None)
ss.setdefault("insurer", memory.load_profile().get("default_insurer", "atlas_marine"))
ss.setdefault("reviewed", []); ss.setdefault("confirmed", [])     # coordinator decisions, keyed to document content
ss.setdefault("view", "desk")                                     # desk | rules | reports
ss.setdefault("current", None)                                    # key of the open claim: a sample name or NEW-n
ss.setdefault("texts", {})                                        # this session's version of each claim (new claims, added documents)
ss.setdefault("new_ids", [])                                      # claims created in this session, in order
ss.setdefault("activity", {})                                     # claim key -> [(time, what happened)]
ss.setdefault("sent", {})                                         # claim key -> {"date", "n"} once requests were sent

def reset_acks(): ss.reviewed = []; ss.confirmed = []

def who():
    prof = memory.load_profile()
    return prof.get("user", "unknown"), prof.get("role", "coordinator")

def log_activity(text):
    if ss.current: ss.activity.setdefault(ss.current, []).append((datetime.now().strftime("%H:%M"), text))

def check():
    prof = memory.load_profile(); t = time.perf_counter()
    ss.out = graph.run(ss.claim, insurer_id=ss.insurer, profile=prof, reviewed=ss.reviewed, confirmed=ss.confirmed)
    audit.log_run(ss.out, ss.claim, ss.insurer, actor=prof.get("user", "unknown"), role=prof.get("role", "coordinator"),
                  latency_ms=(time.perf_counter() - t) * 1000)
    log_activity(f"Checked against {INSURERS[ss.insurer]} rules: {status_of(ss.out)[1].lower()}")

def set_claim(text, run=True, keep_acks=False):
    ss.claim = text; ss.ver += 1; ss.out = None
    if ss.current and text.strip(): ss.texts[ss.current] = text
    if not keep_acks: reset_acks()
    if run and text.strip(): check()

def claim_text(key):
    return ss.texts.get(key) or (SAMPLE_DIR / f"{key}.txt").read_text()

def open_claim(key):
    ss.current = key; ss.view = "desk"; set_claim(claim_text(key))

def new_claim(text, how):
    key = f"NEW-{len(ss.new_ids) + 1}"
    ss.new_ids = ss.new_ids + [key]; ss.current = key; ss.view = "desk"
    log_activity(f"Claim created from {how}")
    set_claim(text)

def discard_claim():
    key = ss.current
    ss.new_ids = [k for k in ss.new_ids if k != key]
    for d in (ss.texts, ss.activity, ss.sent): d.pop(key, None)
    close_claim()

def mark_reviewed(notice):
    """Coordinator has read the flagged document. Logged; the notice stops blocking 'ready' for this exact text only."""
    actor, role = who()
    audit.log_action("security_notice_reviewed", ss.claim, actor, role, doc_id=notice["doc_id"])
    log_activity(f"Marked {notice['doc_id']} as reviewed")
    ss.reviewed = ss.reviewed + [notice["key"]]; check()

def confirm_document(m):
    """Coordinator says the document belongs to this claim despite its shipment ID. Logged and kept on the packet."""
    actor, role = who()
    audit.log_action("shipment_mismatch_confirmed", ss.claim, actor, role, doc_id=m["doc_id"])
    log_activity(f"Confirmed {m['doc_id']} belongs to this claim")
    ss.confirmed = ss.confirmed + [m["key"]]; check()

def remove_document(doc_id):
    actor, role = who()
    audit.log_action("document_removed", ss.claim, actor, role, doc_id=doc_id)
    log_activity(f"Removed {doc_id} from the claim")
    set_claim(tools.remove_document(ss.claim, doc_id), keep_acks=True)

def mark_sent(n):
    actor, role = who()
    audit.log_action("requests_sent", ss.claim, actor, role, doc_id=f"{n} requests")
    ss.sent = {**ss.sent, ss.current: {"date": AS_OF, "n": n}}
    log_activity(f"Sent {n} request{'s' if n != 1 else ''} to the customer")

def sync_edit(key, run=False):
    """run=True for the New-claim box: the check starts as soon as the pasted text is applied (no second click)."""
    if run and not ss.current and ss[key].strip():
        reset_acks(); new_claim(ss[key], "pasted text"); return
    ss.claim = ss[key]; ss.out = None
    if ss.current and ss.claim.strip(): ss.texts[ss.current] = ss.claim
    if run and ss.claim.strip():
        reset_acks(); check()

def editor(height, placeholder="", run=False):
    key = f"edit_{ss.ver}"
    st.text_area("Document text", value=ss.claim, key=key, height=height, label_visibility="collapsed",
                 placeholder=placeholder, on_change=sync_edit, args=(key, run))

def change_insurer(key):
    ss.insurer = ss[key]
    if ss.out: check()

def use_uploads():
    parts = []
    for u in ss.uploads or []:
        text = u.getvalue().decode("utf-8", "ignore"); stem = Path(u.name).stem
        parts.append(text if text.lstrip().startswith("---") else f"--- {stem.replace('_', ' ').title()} ({stem}) ---\n{text}")
    new_claim("\n".join(parts), f"{len(parts)} uploaded file{'s' if len(parts) != 1 else ''}")

def add_document():
    if ss.extra.strip():
        text = ss.extra.strip(); ss.extra = ""
        log_activity("Added a document from the customer")
        set_claim(ss.claim.rstrip() + "\n" + text, keep_acks=True)

def remember(shipper, items):
    try:
        for i in items: memory.remember_gap(shipper, i)
        log_activity(f"Saved {and_list(tools.DOC_NAMES.get(i, i) for i in items)} to {shipper}'s history")
    except ValueError as e:
        st.toast(f"Not saved: {e}")

def close_claim(): ss.current = None; set_claim("", run=False)

def set_view(v): ss.view = v; close_claim()

REASON_LABELS = {"missed_issue": "It missed a problem", "false_alarm": "It flagged something that was fine", "unclear_request": "A request was unclear",
                 "wrong_extraction": "It read a document wrongly", "other": "Something else"}

def send_feedback(trace_id, rating):
    reason = ss.get(f"reason_{trace_id}", "other") if rating == "down" else None
    try:
        feedback.record(trace_id, rating, reason); ss.setdefault("rated", set()).add(trace_id); st.toast("Thanks. Your feedback was saved.")
        log_activity(f"Rated the check {'useful' if rating == 'up' else 'not useful'}")
    except ValueError as e:
        st.toast(f"Feedback not saved: {e}")

@st.cache_data(show_spinner=False)
def queue_row(text, insurer, profile_json):
    out = graph.run(text, insurer_id=insurer, profile=json.loads(profile_json), summary=False)     # status only
    docs = tools.parse_documents(text)
    bol = next((d for d in docs if d["doc_type"] == "bill_of_lading"), None)
    goods = (re.search(r"Goods:\s*(.+?)\.", bol["text"]) or [None, ""])[1] if bol else ""
    checked = next((d for d in out.get("docs", []) if d["doc_type"] == "bill_of_lading"), None)
    f = checked["fields"] if checked else tools.extract_fields(bol) if bol else {}      # includes verified AI-read fields
    comp = out.get("completeness", [])
    return {"shipment": f.get("shipment_id"), "goods": goods, "shipper": f.get("shipper"), "consignee": f.get("consignee"),
            "have": sum(c["status"] == "present" for c in comp), "need": len(comp), "status": status_of(out),
            "due": (out.get("packet", {}).get("notice_of_loss_due") or "")[:10], "docs": len(docs),
            "next": next_step(out), "questions": len(out.get("questions", [])),
            # read only by the desk assistant (structured results, never document text)
            "missing": [tools.DOC_NAMES.get(c["item"], c["item"]) for c in comp if c["status"] == "missing"],
            "incomplete": [f"{tools.DOC_NAMES.get(c['item'], c['item'])} ({c['source_document']}): missing "
                           + ", ".join(tools.FIELD_NAMES.get(g, g) for g in c.get("missing_fields", [])) for c in comp if c["status"] == "incomplete"],
            "mismatches": [f"{m['doc_id']} is for shipment {m['found']}, not {m['expected']}" for m in out.get("mismatches", [])],
            "conflicts": [f"{x['note']}: {x['doc_a']} says {x['value_a']}, {x['doc_b']} says {x['value_b']}"
                          for x in out.get("findings", []) if x["type"] == "conflict"],
            "requests": [q["question"] for q in out.get("questions", [])],
            "ai_read": len((out.get("ai_reader") or {}).get("filled", []))}


def desk_snapshot(rows):
    """What the desk assistant may see: one dict per claim, built from the check results (no document text)."""
    snap = []
    for k, r in rows.items():
        sent = ss.sent.get(k)
        hold = r["status"][1] == "On hold"
        snap.append({"claim": k, "shipment": r["shipment"], "shipper": r["shipper"], "consignee": r["consignee"], "goods": r["goods"],
                     "status": r["status"][1], "documents": f"{r['have']} of {r['need']} required documents in" if r["need"] else "",
                     "notice_due": None if hold else r["due"] or None,
                     "days_left": None if hold or not r["due"] else ui.days_left(r["due"], AS_OF),
                     "next_step": f"Requests sent {sent['date']}; waiting for the reply" if sent and r["status"][1] == "Waiting on customer" else r["next"],
                     "missing_documents": r["missing"], "incomplete_documents": r["incomplete"], "shipment_mismatches": r["mismatches"],
                     "conflicts": r["conflicts"], "open_requests_to_customer": r["requests"],
                     "details_read_by_ai_reader": r["ai_read"], "new_this_session": k in ss.new_ids})
    return snap


def ask_desk(snapshot):
    q = ss.get("ask_q", "")
    ans = {"q": q, **assistant.answer(q, snapshot, AS_OF)}
    ss.chat = (ss.get("chat", []) + [ans])[-6:]                     # last few exchanges, this session only
    actor, role = who()
    audit.log_action("assistant_question", "", actor, role, doc_id=",".join(ans["sources"]) or "-")   # no question text kept


ASK_MSG = {"off": "The assistant is off on this server.", "empty": "Type a question first.",
           "too_long": f"Please keep the question under {assistant.MAX_QUESTION} characters.",
           "busy": "I am busy right now (the free Gemini tier allows a few questions a minute). Try again shortly.",
           "error": "I could not reach Gemini. The desk is unaffected.",
           "no_answer": "I found no answer. Try naming the shipment number.",
           "unverified": "My answer mentioned a date or day count I could not confirm from the desk, so I held it back. "
                         "Open the claim to see its deadline.",
           "withheld": "My answer mentioned fault, coverage or payment, so it was held back. The insurer decides those."}


def assistant_button(profile):
    """Round button fixed at the bottom right of every page; opens the desk assistant."""
    if not assistant.enabled(): return
    rows = {k: queue_row(claim_text(k), ss.insurer, json.dumps(profile, sort_keys=True)) for k in EXAMPLES + ss.new_ids}
    with st.container(key="askfab"):
        with st.popover("Ask", icon=":material/forum:", help="Ask the desk assistant"):
            H(ui.chat_head())
            chat = ss.get("chat", [])
            if not chat:
                H(ui.chat_empty())
            for a in chat:
                if a["status"] == "ok":
                    src = ", ".join(escape(rows[c]["shipment"] or c) for c in a["sources"] if c in rows)
                    H(ui.chat_turn(escape(a["q"]), escape(a["answer"]), src))
                else:
                    H(ui.chat_turn(escape(a["q"]), escape(ASK_MSG[a["status"]]), "", tone="warn"))
            with st.form("askform", border=False, clear_on_submit=True, enter_to_submit=True):
                a1, a2 = st.columns([5, 1.3], vertical_alignment="center")
                a1.text_input("Ask the desk", key="ask_q", label_visibility="collapsed", max_chars=assistant.MAX_QUESTION,
                              placeholder="e.g. What is the status of FF-9120?")
                a2.form_submit_button("Send", type="primary", width="stretch", on_click=ask_desk, args=(desk_snapshot(rows),))

def next_step(out, sent=None):
    """One line telling the coordinator what to do next with this claim."""
    tone, status = status_of(out)
    if out.get("outcome") == "asked_user":
        m = (out.get("mismatches") or [{}])[0]
        return f"{m.get('doc_id', 'A document')} is from another shipment"
    if out.get("outcome") == "response_only": return "Upload readable documents"
    if status == "Ready to file": return "File with the insurer"
    if status == "Needs review": return "Review the flagged document"
    if sent: return f"Requests sent {ui.nice_date(sent['date'])} · waiting for the reply"
    n = len(out.get("questions", []))
    return f"Send {n} request{'s' if n != 1 else ''} to the customer" if n else "Check the documents"

# ---------------- navigation rail + top bar ----------------
input_error = security.check_size(security.normalize(ss.claim)) if ss.claim.strip() else None
docs = tools.parse_documents(ss.claim) if ss.claim.strip() and not input_error else []
H(ui.rail(versioning.APP_VERSION, ai_reader.enabled()))
with st.container(key="rail"):
    for v, label, icon in (("desk", "Claims desk", ":material/inbox:"), ("rules", "Insurer rules", ":material/rule:"),
                           ("reports", "Reports", ":material/monitoring:")):
        st.button(label, key=f"nav_{v}", icon=icon, help=label, on_click=set_view, args=(v,),
                  type="primary" if ss.view == v else "secondary")
TITLES = {"desk": "Claims desk", "rules": "Insurer rules", "reports": "Reports"}
bar, ins = st.columns([3, 1.3], vertical_alignment="center")
bar.markdown(ui.topbar(TITLES[ss.view], AS_OF, INSURERS[ss.insurer] if ss.view == "desk" else ""), unsafe_allow_html=True)
if ss.view == "desk":
    ins.selectbox("Insurer", list(INSURERS), index=list(INSURERS).index(ss.insurer), format_func=lambda i: f"Insurer: {INSURERS[i]}",
                  key=f"ins_{ss.ver}", on_change=change_insurer, args=(f"ins_{ss.ver}",), label_visibility="collapsed")
H(ui.RULE)
profile = memory.load_profile()
assistant_button(profile)

# =============================== INSURER RULES ===============================
if ss.view == "rules":
    lists = {i: tools.load_checklist(i) for i in tools.CHECKLISTS}
    H(ui.rules_matrix(lists, {i: INSURERS[i] for i in lists}, NAME))
    st.caption("The same documents can be complete for one insurer and incomplete for another. Pick the insurer on the "
               "Claims desk and every claim is checked again against that insurer's list. All three checklists are synthetic.")
    cols = st.columns(len(lists))
    for col, (i, cl) in zip(cols, lists.items()):
        with col.expander(f"{INSURERS[i]}: full wording"):
            for r in cl["requirements"]:
                st.markdown(f"`{r['id']}` {r['text']}")
            st.caption(f"Checklist version {cl.get('version', 'n/a')}")
    st.stop()

# =============================== REPORTS ===============================
if ss.view == "reports":
    from ops import report as ops_report
    logs = config.DATA_DIR / "logs"
    summ = ops_report.summarize(ops_report.load(logs / "audit.jsonl"), ops_report.load(logs / "feedback.jsonl"))
    H(ui.report_page(summ, ops_report.evaluate(summ)))
    st.caption("Built from this server's audit and feedback logs, which hold no document text. "
               "On Streamlit Community Cloud these logs reset when the app restarts. The same numbers come from python ops/report.py.")
    st.write("")
    cmp_file = Path(__file__).parent / "eval" / "results" / "reader_comparison.json"
    st.markdown("**Rules versus AI reader**")
    if cmp_file.exists():
        cmp = json.loads(cmp_file.read_text())
        label = {"rules": "Rules only", "ai": "AI only", "hybrid": "Rules + AI (used by the app)"}
        sets = list(dict.fromkeys(r["set"] for r in cmp["summary"]))
        cell = {(r["set"], r["mode"]): r for r in cmp["summary"]}
        H(ui.table(["Reader"] + [x[0].upper() + x[1:] for x in sets],
                   [[escape(label[m])] + [f"{cell[(x, m)]['pass']}/{cell[(x, m)]['of']}"
                                          + (f" · <b>{cell[(x, m)]['false_ready']} false ready</b>" if cell[(x, m)]["false_ready"] else "")
                                          for x in sets] for m in ("rules", "ai", "hybrid")]))
        st.caption(f"From python eval/compare_readers.py with {cmp['model']}. A case passes only if every check is right. "
                   "Unseen cases were written after the reader was built. False ready means a claim called ready when it is not.")
    else:
        st.caption("No comparison recorded yet. Run python eval/compare_readers.py --record with a Gemini key.")
    st.stop()

# =============================== DESK: claims queue ===============================
if not docs:
    if input_error:
        H(ui.alert("bad", f"<b>Upload not checked.</b> {escape(input_error)}"))
    elif ss.current:
        H(ui.alert("warn", f"<b>{escape(ss.current)} has no readable documents.</b> Each document must start with a title line "
                           "such as --- Bill of Lading (BOL-4471) ---."))
    pj = json.dumps(profile, sort_keys=True)
    rows = {k: queue_row(claim_text(k), ss.insurer, pj) for k in EXAMPLES + ss.new_ids}
    left_days = [ui.days_left(r["due"], AS_OF) for r in rows.values() if r["due"] and r["status"][1] != "On hold"]
    count = lambda label: sum(r["status"][1] == label for r in rows.values())
    H(ui.kpis([("Notice due within 7 days", sum(d is not None and d <= 7 for d in left_days), "urgent"),
               ("Waiting on customer", count("Waiting on customer") + count("Needs review"), "warn"),
               ("On hold", count("On hold"), "bad"), ("Ready to file", count("Ready to file"), "ok")]))

    f1, f2, f3 = st.columns([2.2, 2.4, 1.2], vertical_alignment="center")
    q = f1.text_input("Search", placeholder="Search shipment, shipper or consignee", label_visibility="collapsed", key="q")
    FILTERS = {"All": None, "Waiting": ("Waiting on customer", "Needs review"), "On hold": ("On hold",), "Ready": ("Ready to file",)}
    flt = f2.segmented_control("Status", list(FILTERS), default="All", key="flt", label_visibility="collapsed") or "All"
    sort = f3.selectbox("Sort", ["Deadline first", "Shipment", "Newest first"], key="sort", label_visibility="collapsed")

    def keep(k, r):
        hay = " ".join(str(r.get(x) or "") for x in ("shipment", "shipper", "consignee", "goods")) + " " + k
        return (not q or q.lower() in hay.lower()) and (not FILTERS[flt] or r["status"][1] in FILTERS[flt])
    shown = [(k, r) for k, r in rows.items() if keep(k, r)]
    if sort == "Deadline first":
        shown.sort(key=lambda kr: (kr[1]["status"][1] != "On hold", ui.days_left(kr[1]["due"], AS_OF) if kr[1]["due"] else 10**6))
    elif sort == "Shipment":
        shown.sort(key=lambda kr: (kr[1]["shipment"] or "", kr[0]))
    else:
        order = {k: i for i, k in enumerate(EXAMPLES + ss.new_ids)}
        shown.sort(key=lambda kr: -order[kr[0]])

    with st.container(border=True):
        widths = [12, 1.3]
        h1, _ = st.columns(widths, vertical_alignment="center")
        h1.markdown(ui.QHEAD, unsafe_allow_html=True)
        if not shown:
            H('<div class="qsep"></div><div class="empty">No claims match. Clear the search or pick another status.</div>')
        for k, r in shown:
            H('<div class="qsep"></div>')
            c = st.columns(widths, vertical_alignment="center")
            tone, status = r["status"]
            hold = status == "On hold"
            sent = ss.sent.get(k) if status == "Waiting on customer" else None
            nxt = (f"Requests sent {ui.nice_date(sent['date'])} · waiting for the reply" if sent else r["next"])
            docs_html = ui.meter(r["have"], r["need"]) if r["need"] else f'<span class="meter">{r["docs"]} received</span>'
            c[0].markdown(ui.qrow(tone, r["shipment"], r["goods"], f"{r['shipper'] or 'Unknown shipper'} → {r['consignee'] or 'unknown'}",
                                  nxt, docs_html, status, ui.due_cell(r["due"], AS_OF, paused=hold),
                                  tag="New" if k in ss.new_ids else ("Edited" if k in ss.texts else "")), unsafe_allow_html=True)
            c[1].button("Open", key=f"open_{k}", on_click=open_claim, args=(k,), width="stretch")

    st.write("")
    left, right = st.columns([1.6, 1])
    with left:
        with st.container(border=True):
            st.markdown("**New claim**")
            st.caption("Upload the claim documents as .txt files, or paste their text. The claim is checked at once and added to the desk.")
            st.file_uploader("Claim documents", type=["txt"], accept_multiple_files=True, key="uploads", label_visibility="collapsed")
            st.button("Create claim from files", on_click=use_uploads, disabled=not ss.get("uploads"), type="primary")
            with st.expander("Paste document text instead"):
                editor(180, "Start each document with a title line, for example:\n--- Bill of Lading (BOL-4471) ---\nShipment ID: BL-4471. Shipper: ...",
                       run=True)
                st.button("Create claim from text", help="Pasted text is checked as soon as you click outside the box.")
    with right:
        with st.container(border=True):
            st.markdown("**Shipper history**")
            gaps = profile.get("recurring_gaps", {})
            if gaps:
                for s, items in gaps.items():
                    st.markdown(f"{s} has often forgotten the {and_list(tools.DOC_NAMES.get(i, i) for i in items)}.")
                st.caption("These documents are asked for first on that shipper's next claim.")
            else:
                st.caption("Nothing saved yet.")
    st.stop()

# =============================== CLAIM VIEW ===============================
out = ss.out
bol = next((d for d in docs if d["doc_type"] == "bill_of_lading"), None)
checked = next((d for d in (out or {}).get("docs", []) if d["doc_type"] == "bill_of_lading"), None)
f = checked["fields"] if checked else tools.extract_fields(bol) if bol else {}           # includes verified AI-read fields
shipment = (out or {}).get("shipment_id") or f.get("shipment_id")
shipper = (out or {}).get("shipper") or f.get("shipper")
p = (out or {}).get("packet", {})
comp = (out or {}).get("completeness", [])
conflicts = [x for x in (out or {}).get("findings", []) if x["type"] == "conflict"]
missing = [c for c in comp if c["status"] == "missing"]
incomplete = [c for c in comp if c["status"] == "incomplete"]
qs = (out or {}).get("questions", [])
tone, status = status_of(out)
blocked = tone == "bad"
due = (p.get("notice_of_loss_due") or "")[:10]

nav_l, nav_r = st.columns([4, 1])
nav_l.button("← All claims", on_click=close_claim, type="tertiary")
if ss.current in ss.new_ids:
    nav_r.button("Remove from desk", on_click=discard_claim, type="tertiary", width="stretch",
                 help="Removes this new claim from the desk for this session. The audit log keeps its record.")
goods = (re.search(r"Goods:\s*(.+?)\.", bol["text"]) or [None, ""])[1] if bol else ""
subline = " · ".join(x for x in [goods, f"{shipper or 'Unknown shipper'} → {f.get('consignee') or 'unknown consignee'}"] if x)
strip = ui.doc_strip([(c["status"], NAME(c["item"]), c["source_document"]) for c in comp]) if comp else ""
H(ui.claim_header(shipment, tone, status, subline, ui.due_cell(due, AS_OF, paused=blocked or not out), strip))

# Security notices come first: the coordinator must look at a flagged document before acting on anything below it.
notices = (out or {}).get("security_notices", [])
open_notices = [n for n in notices if n["kind"] == "instruction_like_text" and not n.get("reviewed")]
if notices:
    for n in notices:
        if n["kind"] != "instruction_like_text":
            H(ui.alert("idle", escape(n["note"]) + "."))
        elif n.get("reviewed"):
            H(ui.alert("idle", f"<b>{escape(n['doc_id'])} reviewed.</b> You confirmed you read it; its instruction-like text "
                               "was ignored by the checks. This review is recorded in the audit log."))
        else:
            H(ui.alert("bad", f"<b>Review this document first.</b> {escape(n['note'])}. Until you mark it as reviewed, "
                              "the claim cannot show as ready."))
            if n.get("excerpt"):
                with st.expander(f"Show the flagged text in {n['doc_id']}", expanded=True):
                    st.text(n["excerpt"])                                   # st.text never renders HTML or Markdown
            st.button(f"Mark {n['doc_id']} as reviewed", key=f"rev_{n['key']}", on_click=mark_reviewed, args=(n,), type="primary",
                      help="Confirms you read this document and will not act on the instruction in it. Recorded in the audit log.")

if not out:
    H(ui.alert("idle", "The documents changed since the last check. Click <b>Check claim</b> to update the results."))
elif blocked:
    H(ui.alert("bad", "<b>Check stopped.</b> One document belongs to a different shipment, so nothing else was checked. "
                      "Remove it, or confirm it belongs to this claim, below."))
elif tone == "ok":
    H(ui.alert("ok", "<b>All required documents are in and they agree.</b> This claim can be filed with the insurer."))
else:
    bits = []
    if missing: bits.append(f"{len(missing)} document{'s' if len(missing) > 1 else ''} missing")
    if incomplete: bits.append(f"{len(incomplete)} incomplete")
    if conflicts: bits.append(f"{len(conflicts)} mismatch{'es' if len(conflicts) > 1 else ''} between documents")
    if bits:
        sent = ss.sent.get(ss.current)
        if sent:
            H(ui.alert("warn", f"<b>{escape(', '.join(bits).capitalize())}.</b> Requests sent {escape(ui.nice_date(sent['date']))}. "
                               "Add the customer's reply below when it arrives."))
        else:
            lead = "After reviewing the flagged document, send" if open_notices else "Send"
            H(ui.alert("warn", f"<b>{escape(', '.join(bits).capitalize())}.</b> {lead} the requests below to the customer, then add their reply."))
    else:
        H(ui.alert("warn", "<b>Every required document is in.</b> Mark the flagged document as reviewed to finish the check."))

if out and (out.get("ai_reader") or {}).get("filled"):
    n_ai = len(out["ai_reader"]["filled"])
    H(ui.alert("idle", f"<b>The AI reader filled {n_ai} detail{'s' if n_ai != 1 else ''} the rules could not read.</b> "
                       "Each one was checked against the document's own words. See the AI reader tab."))

main, side = st.columns([2.3, 1], gap="large")

# ---------------- side: documents + shipper history + actions ----------------
with side:
    rows = []                                   # required documents are in the header strip; list only the rest here
    if comp:
        required = {c["item"] for c in comp}
        extra = [d for d in docs if d["doc_type"] not in required]
    else:
        extra = docs
    mism = {m["doc_id"] for m in (out or {}).get("mismatches", [])}
    for d in extra:
        informal = d["doc_type"] in ("email", "other") or d["doc_type"] not in tools.DOC_NAMES
        t = "bad" if d["doc_id"] in mism else ("idle" if informal else "brand")
        sub = ("Different shipment" if d["doc_id"] in mism else "Informal, not on the checklist" if informal
               else "Not required by this insurer" if comp else d["doc_id"])
        name = d["doc_id"] if d["doc_id"] == d["header"] else f"{NAME(d['doc_type'])} · {d['doc_id']}"
        rows.append((t, "✉" if d["doc_type"] == "email" else "•", name, sub, False))
    H(ui.doc_panel("Other documents in the file" if comp else f"Documents ({len(docs)} in file)", rows,
                   empty="None. Every document in the file is on the checklist."))
    a, b = st.columns(2)
    a.button("Check claim" if not out else "Check again", type="primary", on_click=check, width="stretch")
    with b.popover("Edit text", width="stretch"):
        editor(320)
    st.write("")
    known = profile.get("recurring_gaps", {}).get(shipper, [])
    H(ui.mem_panel(shipper, and_list(tools.DOC_NAMES.get(i, i) for i in known) if known else ""))
    new = [c["item"] for c in missing if c["item"] not in set(known)]
    if shipper and new:
        st.button("Save missing items to history", on_click=remember, args=(shipper, new), width="stretch",
                  help=f"Remember that {shipper} often forgets the {and_list(tools.DOC_NAMES.get(n, n) for n in new)}. "
                       "Next time, these documents are asked for first.")

# ---------------- main: work area ----------------
with main:
    if not out:
        st.stop()
    if blocked:
        with st.container(border=True):
            st.markdown("**Please confirm**")
            H(ui.requests(qs))
            for m in out.get("mismatches", []):
                r1, r2 = st.columns(2)
                r1.button(f"Remove {m['doc_id']} from this claim", key=f"rm_{m['key']}", on_click=remove_document,
                          args=(m["doc_id"],), type="primary", width="stretch",
                          help="Takes the document out of this claim and checks the rest. Recorded in the audit log.")
                r2.button(f"Confirm {m['doc_id']} belongs here", key=f"ok_{m['key']}", on_click=confirm_document,
                          args=(m,), width="stretch",
                          help="Use only if the shipment ID on the document is a typo. The check continues, the confirmation "
                               "is listed on the claim summary, and it is recorded in the audit log.")
        with st.expander("Activity"):
            H(ui.activity(ss.activity.get(ss.current, [])))
        with st.expander("Audit log"):
            H(ui.audit(out["trace"]))
        st.stop()

    air = out.get("ai_reader") or {}
    tabs = st.tabs([f"Requests ({len(qs)})", "Checklist", f"AI reader ({len(air.get('filled', []))})" if air.get("filled") else "AI reader",
                    "Cartons", "Timeline", "Summary", "Activity", "Audit log"])
    with tabs[0]:
        if not qs:
            st.success("Nothing to request. Every required document is in and the documents agree.")
        else:
            with st.container(border=True):
                H(ui.requests(qs))
            msg = ("Hello,\n\nTo complete the cargo claim for shipment " + str(shipment or "") + ", we still need the following:\n\n"
                   + "\n".join(f"{i}. {q['question']}" for i, q in enumerate(qs, 1)) + "\n\nThank you.")
            with st.expander("Email draft to the customer"):
                st.code(msg, language=None, wrap_lines=True)
            sent = ss.sent.get(ss.current)
            if sent:
                st.caption(f"{sent['n']} request{'s' if sent['n'] != 1 else ''} sent to the customer on {ui.nice_date(sent['date'])}.")
            else:
                st.button(f"Mark {len(qs)} request{'s' if len(qs) != 1 else ''} as sent", on_click=mark_sent, args=(len(qs),),
                          help="Use after you email the requests above. Recorded in the audit log and the claim activity.")
        with st.expander("Add a document the customer sent"):
            st.text_area("New document", key="extra", height=110, label_visibility="collapsed",
                         placeholder="--- Packing List (PL-5520) ---\nRef: BL-4471. 50 cartons, total weight 1,250 kg. Date: 1 March 2026.")
            st.button("Add and check again", type="primary", on_click=add_document)

    with tabs[1]:
        st.caption(f"Requirements from {INSURERS[ss.insurer]}.")
        H("".join(ui.check_row(c["status"], NAME(c["item"]), c["source_document"], c["requirement"], c["note"]) for c in comp))

    with tabs[2]:
        st.caption("Gemini reads the details the rules could not read, such as new wording or abbreviations. It must quote the "
                   "exact words from the document; the code then checks those words are really there and converts them itself. "
                   "Anything it cannot verify is refused, so the detail stays missing and the customer is asked. The model never "
                   "decides readiness, mismatches or deadlines.")
        stt = air.get("status", "off")
        if stt.startswith("off"):
            H(ui.alert("idle", "<b>The AI reader is off on this server</b> (no Gemini API key), so every detail below was read by the rules."))
        elif stt.startswith("not needed"):
            H(ui.alert("ok", "<b>Not needed for this claim.</b> The rules read every detail, so nothing was sent to the model."))
        elif stt.startswith("failed") or stt.startswith("skipped"):
            H(ui.alert("warn", f"<b>The model could not be reached</b> ({escape(stt)}). The rule-based result is shown unchanged."))
        else:
            H(ui.alert("ok" if air.get("filled") else "idle", f"<b>Model {escape(air.get('model', ''))}:</b> "
                       f"{len(air.get('filled', []))} detail(s) accepted, {len(air.get('rejected', []))} refused by verification."))
        fn = lambda k: tools.FIELD_NAMES.get(k, k.replace("_", " "))
        if air.get("filled"):
            st.markdown("**Read by the AI and verified**")
            H(ui.table(["Document", "Detail", "Words quoted from the document", "Value used"],
                       [[escape(x["doc_id"]), escape(fn(x["field"])), escape(x["text"]), escape(str(x["value"]))] for x in air["filled"]],
                       ("id", "", "q", "")))
        if air.get("rejected"):
            st.markdown("**Proposed by the AI and refused**")
            H(ui.table(["Document", "Detail", "Words the model proposed", "Why it was refused"],
                       [[escape(x["doc_id"]), escape(fn(x["field"])), escape(x["text"]), escape(x["reason"])] for x in air["rejected"]],
                       ("id", "", "q", "why")))
        for x in air.get("skipped", []):
            H(ui.alert("idle", f"<b>{escape(x['doc_id'])} was not sent to the model:</b> {escape(x['reason'])}."))

    with tabs[3]:
        r = out.get("recon")
        if r: H(ui.cartons(r))
        for x in out.get("findings", []):
            why = (x.get("basis") or {}).get("text")
            if x["type"] == "conflict":
                H(ui.finding(f"{x['note']}: {x['doc_a']} says {x['value_a']}, but {x['doc_b']} says {x['value_b']}.", why, "bad"))
            else:
                H(ui.finding(x["note"], why, "ok"))
        if not r and not out.get("findings"):
            st.caption("The delivery receipt has no carton counts to compare.")

    with tabs[4]:
        H(ui.timeline(out.get("timeline", [])))

    with tabs[5]:
        rows = [("Shipment", escape(str(shipment or "—"))), ("Insurer", escape(INSURERS[ss.insurer])), ("Status", escape(status)),
                ("Notice of loss due", escape(ui.nice_date(due)) if due else "—")]
        if p.get("unresolved_issues"):
            rows.append(("Still open", "<br>".join(escape(i) for i in p["unresolved_issues"])))
        if p.get("coordinator_confirmations"):
            rows.append(("Confirmed by coordinator", "<br>".join(escape(i) for i in p["coordinator_confirmations"])))
        rows.append(("Documents in file", "<br>".join(escape(d["doc_id"] if d["doc_id"] == d["header"] else f"{NAME(d['doc_type'])} · {d['doc_id']}")
                                                    for d in docs)))
        if out.get("summary"): rows.append(("Summary", escape(out["summary"])))
        with st.container(border=True):
            H(ui.summary(rows))
        if out.get("guardrail_hits"):
            st.error("Some wording about fault, coverage or payment was found, so the written summary was held back.")
        elif out.get("summary_withheld"):
            st.warning(f"The written summary was held back ({out['summary_withheld']}). The checks above are unaffected.")
        st.caption(p.get("note", ""))
        tid = out.get("trace_id")
        if tid and tid not in ss.get("rated", set()):
            with st.container(border=True):
                st.markdown("**Was this check useful?**")
                a, b, c = st.columns([1, 1, 2.2], vertical_alignment="center")
                a.button("Useful", key=f"up_{tid}", on_click=send_feedback, args=(tid, "up"), width="stretch")
                b.button("Not useful", key=f"dn_{tid}", on_click=send_feedback, args=(tid, "down"), width="stretch")
                c.selectbox("If not useful, what went wrong?", list(REASON_LABELS), format_func=REASON_LABELS.get,
                            key=f"reason_{tid}", label_visibility="collapsed")
        elif tid:
            st.caption("Feedback received. Thank you.")
        st.download_button("Download summary (JSON)", json.dumps({k: out.get(k) for k in
                           ("packet", "completeness", "findings", "timeline", "questions")}, indent=2),
                           file_name=f"claim_{shipment or 'summary'}.json", mime="application/json")

    with tabs[6]:
        st.caption("What happened to this claim in this session. The permanent record is the audit log, which keeps no document text.")
        H(ui.activity(ss.activity.get(ss.current, [])))

    with tabs[7]:
        st.caption(f"Each step of the check: what it set out to do, the tool it used, and what it found. Engine: {graph.engine_name()}.")
        v = versioning.provenance()
        st.caption(f"Trace {out.get('trace_id')} · {out.get('latency_ms')} ms · app {v['app_version']} · prompt {v['prompt_hash']} · rules {v['kb_hash']}")
        H(ui.audit(out["trace"]))
