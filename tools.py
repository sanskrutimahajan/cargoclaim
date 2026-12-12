"""CargoClaim tools: plain, testable functions.
The same functions are (a) called by the orchestration graph and (b) exposed over MCP (mcp_server.py).
Rule-based so the demo runs without an API key; an optional LLM node (llm.py) adds a narrative summary.
"""
import json, re, math
import security
from datetime import datetime, timedelta
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).parent
DOC_TYPES = {
    "bill of lading": "bill_of_lading", "commercial invoice": "commercial_invoice",
    "packing list": "packing_list", "delivery receipt": "delivery_receipt",
    "damage report": "damage_report", "photos": "photos", "email": "email",
}
DOC_NAMES = {"bill_of_lading": "bill of lading", "commercial_invoice": "commercial invoice", "packing_list": "packing list",
             "delivery_receipt": "delivery receipt", "damage_report": "damage report", "photos": "photos",
             "email": "email", "other": "other document"}
FIELD_NAMES = {"shipment_id": "shipment number", "shipper": "shipper", "consignee": "consignee", "quantity": "carton count",
               "value": "declared value", "weight": "weight", "date": "date", "good": "cartons in good condition",
               "damaged": "damaged cartons", "signed": "signature", "surveyor": "surveyor name"}
FORMAL = {"bill_of_lading", "commercial_invoice", "packing_list", "delivery_receipt", "damage_report", "photos"}

# ---------------- RAG: TF-IDF retriever over the guidance knowledge base ----------------
STOP = set("a an the of to and or in on for is are be it its this that with as by at from not no any every each "
           "can you your please was were has have which what does do should".split())
def _tok(s): return [w for w in re.findall(r"[a-z]+", s.lower()) if w not in STOP]

CHECKLISTS = {"atlas_marine": "atlas_checklist.json",            # insurer_id -> knowledge-base file (add insurers here)
              "bluewater_mutual": "bluewater_checklist.json",
              "keel_compass": "keel_compass_checklist.json"}

def load_checklist(insurer_id="atlas_marine"):
    if insurer_id not in CHECKLISTS:
        raise ValueError(f"Unknown insurer '{insurer_id}'. Known insurers: {sorted(CHECKLISTS)}")
    return json.loads((ROOT / "data" / CHECKLISTS[insurer_id]).read_text())

def load_standards():
    return json.loads((ROOT / "data" / "standards.json").read_text())

def load_kb():
    return json.loads((ROOT / "data" / "guidance_kb.json").read_text())["chunks"]

def retrieve(query, chunks=None, k=3, topic=None):
    """Metadata filter on `topic` (falls back to the whole KB if nothing matches), then TF-IDF scoring
    normalized by chunk length. Local and free; swap for embeddings + a vector store in production."""
    chunks = load_kb() if chunks is None else chunks
    pool = [c for c in chunks if c.get("topic") == topic] if topic else []
    pool = pool or chunks
    df = Counter(w for c in chunks for w in set(_tok(c["title"] + " " + c["text"])))
    idf = lambda w: math.log((len(chunks) + 1) / (df[w] + 1)) + 1
    q = Counter(_tok(query))
    scored = []
    for c in pool:
        toks = _tok(c["title"] + " " + c["text"]); t = Counter(toks)
        s = sum(min(q[w], t[w]) * idf(w) for w in q) / math.sqrt(len(toks) + 1)
        if s > 0: scored.append({**c, "score": round(s, 3)})
    return sorted(scored, key=lambda c: -c["score"])[:k]

def cite(query, topic=None):
    """Top guidance chunk for a question/finding: the 'why' behind it, with its KB id."""
    hits = retrieve(query, k=1, topic=topic)
    return {"kb_id": hits[0]["id"], "title": hits[0]["title"], "text": hits[0]["text"]} if hits else None

def retrieve_checklist(insurer_id="atlas_marine"):
    """Exact lookup by insurer_id: completeness must not depend on similarity."""
    return load_checklist(insurer_id)

# ---------------- parsing & extraction ----------------
MONTHS = {m: i for i, m in enumerate(["january","february","march","april","may","june","july","august",
          "september","october","november","december"], 1)}
MONTHS |= {m[:3]: i for m, i in list(MONTHS.items())} | {"sept": 9}          # "2 Mar 2026", "5 Sept 2026"

def _date_parts(s):
    """(year, month, day) for a date written in a format we read, or None. Does not check that the date exists."""
    s = s.strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", s)
    if m: return tuple(map(int, m.groups()))
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\.?,?\s+(\d{4})$", s)
    if m and m.group(2).lower() in MONTHS:
        return int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if m:                      # slash dates: accept only when day and month cannot be confused (ask, don't guess)
        a, b, y = map(int, m.groups())
        day, mon = (a, b) if a > 12 or a == b else (b, a) if b > 12 else (None, None)
        if day: return y, mon, day
    return None

def _real_date(y, mon, day):
    try: return datetime(y, mon, day).strftime("%Y-%m-%d")
    except ValueError: return None                  # e.g. 31 February: the date does not exist

def norm_date(s):
    parts = _date_parts(s)
    return _real_date(*parts) if parts else None

def is_impossible_date(s):
    """True for a readable date that does not exist (31 February 2026, 2026-13-01). We ask about it instead of crashing."""
    parts = _date_parts(s)
    return bool(parts) and _real_date(*parts) is None

def is_ambiguous_date(s):
    m = re.match(r"(\d{1,2})/(\d{1,2})/\d{4}$", s.strip())
    return bool(m) and int(m.group(1)) <= 12 and int(m.group(2)) <= 12 and m.group(1) != m.group(2)

DATE_RE = r"(\d{1,2}\s+[A-Za-z]+\.?,?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})"

def parse_documents(text):
    """Split text into documents on '--- Title (ID) ---' lines. Text is normalised and IDs made safe first."""
    docs = []
    text = security.normalize(text)
    for i, m in enumerate(security.DOC_SPLIT.finditer(text.strip() + "\n"), 1):
        header, body = m.group(1), " ".join(m.group(2).split())
        base = re.sub(r"\(.*?\)", "", header).lower().strip()
        dtype = next((v for k, v in DOC_TYPES.items() if base.startswith(k)), "other")
        raw_id = (re.search(r"\((.+?)\)", header) or [None, header])[1]
        doc_id, id_notice = security.safe_doc_id(raw_id, i)
        d = {"doc_id": doc_id, "doc_type": dtype, "header": header if doc_id == raw_id else doc_id, "text": body}
        if id_notice: d["id_notice"] = id_notice
        docs.append(d)
    return docs

def remove_document(text, doc_id):
    """Claim text without the document whose (safe) ID is doc_id. Same split as parse_documents, so IDs line up."""
    text = security.normalize(text).strip() + "\n"
    keep, i = [], 0
    for i, m in enumerate(re.finditer(r"---\s*(.+?)\s*---\s*\n(.*?)(?=\n---|\Z)", text, re.S), 1):
        raw_id = (re.search(r"\((.+?)\)", m.group(1)) or [None, m.group(1)])[1]
        if security.safe_doc_id(raw_id, i)[0] != doc_id:
            keep.append(m.group(0).strip("\n"))
    return "\n".join(keep) + "\n" if keep else ""

UNIT = r"(?:cartons?|boxes|box|packages?|pkgs|pieces|pcs)"
COUNT = r"\(?(\d[\d,]*)\)?\s+" + UNIT + r"\b"                    # "50 cartons", "fifty (50) cartons", "1,200 boxes"
ID_LABEL = r"(?:Shipment\s*(?:ID|No\.?|Number)|B/L\s*(?:No\.?|Number)|Bill of Lading\s*No\.?|Ref(?:erence)?)"
NAME = r"(.+?)(?=\.\s+[A-Z][A-Za-z ]*:|\.?\s*$)"                    # up to the next "Label:"; keeps "J. Smith & Co."

def extract_fields(doc):
    t, f = doc["text"], {}
    m = re.search(ID_LABEL + r"\s*:\s*([A-Z]{2,4}-\d+)", t);                     f["shipment_id"] = m and m.group(1)
    m = re.search(r"Shipper\s*:\s*" + NAME, t);                                   f["shipper"] = m and m.group(1).strip()
    m = re.search(r"Consignee\s*:\s*" + NAME, t);                                 f["consignee"] = m and m.group(1).strip()
    m = re.search(COUNT + r"(?!\s+(?:in good|damaged|missing|lost|short))", t) if doc["doc_type"] != "delivery_receipt" else None
    f["quantity"] = int(m.group(1).replace(",", "")) if m else None
    m = re.search(r"Value\s*:\s*\$([\d,]+)", t);                                 f["value"] = m and int(m.group(1).replace(",", ""))
    m = re.search(r"weight\s+([\d,]+)\s*kg", t);                                 f["weight"] = m and int(m.group(1).replace(",", ""))
    if doc["doc_type"] == "delivery_receipt":
        g = re.search(COUNT + r"\s+in good", t); d = re.search(COUNT + r"\s+damaged", t)
        l = re.search(COUNT + r"\s+(?:missing|lost|short)", t)
        f["good"] = int(g.group(1)) if g else None
        f["damaged"] = int(d.group(1)) if d else None
        f["lost"] = int(l.group(1)) if l else 0
        f["signed"] = (re.search(r"Signed\s*:\s*(.+?)\.?$", t) or [None, None])[1]
        m = re.search(r"Received\s*:\s*" + DATE_RE, t); f["date"] = m and norm_date(m.group(1))
    elif doc["doc_type"] == "bill_of_lading":
        m = re.search(r"Ship date\s*:\s*" + DATE_RE, t); f["date"] = m and norm_date(m.group(1))
    elif doc["doc_type"] == "damage_report":
        m = re.search(r"Survey date\s*:\s*" + DATE_RE, t); f["date"] = m and norm_date(m.group(1))
        m = re.search(r"(?:Surveyor|Inspected by)\s*:\s*" + NAME, t); f["surveyor"] = m and m.group(1).strip()
    else:
        m = re.search(r"(?:Date|arrived)\s*:?\s*" + DATE_RE, t); f["date"] = m and norm_date(m.group(1))
    if not f.get("date"):          # keep an unreadable or ambiguous date so we can ask about it precisely
        m = re.search(DATE_RE, t)
        if m and is_ambiguous_date(m.group(1)): f["date_ambiguous"] = m.group(1)
        elif m and is_impossible_date(m.group(1)): f["date_invalid"] = m.group(1)
    if doc["doc_type"] == "photos":
        m = re.search(r"(\d+)\s+photos", t); f["photo_count"] = int(m.group(1)) if m else None
    return {k: v for k, v in f.items() if v is not None}

# ---------------- shipment matching ----------------
def match_shipment(docs):
    """Primary shipment = ID on the bill of lading (else most common). Docs with another ID are mismatches."""
    ids = [(d["doc_id"], d["fields"].get("shipment_id")) for d in docs if d["doc_type"] != "email"]
    bol = next((d["fields"].get("shipment_id") for d in docs if d["doc_type"] == "bill_of_lading"), None)
    primary = bol or (Counter(i for _, i in ids if i).most_common(1) or [(None, 0)])[0][0]
    mism = [{"doc_id": did, "found": sid, "expected": primary} for did, sid in ids if sid and primary and sid != primary]
    return primary, mism

def find_shipper(docs):
    """Shipper named on the bill of lading (else on any document); used to scope long-term memory."""
    order = sorted(docs, key=lambda d: d["doc_type"] != "bill_of_lading")
    return next((d["fields"]["shipper"] for d in order if d["fields"].get("shipper")), None)

# ---------------- checks ----------------
def check_completeness(docs, checklist):
    present_types = {d["doc_type"] for d in docs}
    standards = load_standards()
    out = []
    for req in checklist["requirements"]:
        if req["doc_type"] == "filing_window": continue
        dt = req["doc_type"]
        match = next((d for d in docs if d["doc_type"] == dt), None)
        entry = {"requirement_id": req["id"], "item": dt, "requirement": req["text"],
                 "status": "present" if match else "missing", "source_document": match["doc_id"] if match else ""}
        notes = []
        if match:
            gaps = [fld for fld in standards.get(dt, {}).get("required_fields", []) if fld not in match["fields"]]
            if gaps:
                entry["missing_fields"] = gaps; entry["status"] = "incomplete"
                notes.append("Missing details: " + ", ".join(FIELD_NAMES.get(g, g) for g in gaps))
                if "date" in gaps and match["fields"].get("date_ambiguous"):
                    entry["ambiguous_date"] = match["fields"]["date_ambiguous"]
                    notes.append(f"The date {entry['ambiguous_date']} could be read two ways, so it was not guessed")
                elif "date" in gaps and match["fields"].get("date_invalid"):
                    entry["invalid_date"] = match["fields"]["date_invalid"]
                    notes.append(f"The date {entry['invalid_date']} does not exist, so it was not used")
        elif dt == "damage_report" and "email" in present_types:
            notes.append("We found an email about the damage, but an email does not count as a formal damage report")
        entry["note"] = "; ".join(notes)
        out.append(entry)
    return out

def check_consistency(docs):
    by = {}
    for d in docs: by.setdefault(d["doc_type"], d)
    bol, inv, pod = by.get("bill_of_lading"), by.get("commercial_invoice"), by.get("delivery_receipt")
    pl = by.get("packing_list")
    findings, recon = [], None
    shipped = bol["fields"].get("quantity") if bol else None
    if shipped is not None:
        for name, d in (("commercial invoice", inv), ("packing list", pl)):
            if d and d["fields"].get("quantity") not in (None, shipped):
                findings.append({"type": "conflict", "field": "quantity", "doc_a": bol["doc_id"], "value_a": shipped,
                    "doc_b": d["doc_id"], "value_b": d["fields"]["quantity"], "confidence": "high",
                    "note": f"The {name} shows a different carton count than the bill of lading"})
    if shipped is not None and pod and pod["fields"].get("good") is not None:
        g, dm, ls = pod["fields"]["good"], pod["fields"].get("damaged", 0), pod["fields"].get("lost", 0)
        recon = {"shipped": shipped, "received_in_good_order": g, "damaged": dm, "lost": ls, "is_shortage": ls > 0}
        if g + dm + ls != shipped:
            findings.append({"type": "conflict", "field": "quantity", "doc_a": bol["doc_id"], "value_a": shipped,
                "doc_b": pod["doc_id"], "value_b": f"{g} good + {dm} damaged + {ls} lost = {g+dm+ls}",
                "confidence": "high", "note": "The cartons on the delivery receipt do not add up to the cartons shipped"})
        elif dm > 0 or ls > 0:
            note = f"All cartons are accounted for: {shipped} shipped = {g} in good condition + {dm} damaged + {ls} lost."
            note += " The damaged cartons were delivered, so nothing is missing." if dm and not ls else ""
            note += f" {ls} cartons never arrived, so this is also a shortage claim." if ls else ""
            findings.append({"type": "info", "field": "quantity", "doc_a": bol["doc_id"], "value_a": shipped,
                "doc_b": pod["doc_id"], "value_b": f"{g} good, {dm} damaged, {ls} lost", "confidence": "high", "note": note})
    for dtype in sorted({d["doc_type"] for d in docs} - {"email", "other", "photos"}):      # duplicates must agree
        same = [d for d in docs if d["doc_type"] == dtype]
        for other in same[1:]:
            for key in ("quantity", "good", "damaged", "lost", "date"):
                a, b = same[0]["fields"].get(key), other["fields"].get(key)
                if a is not None and b is not None and a != b:
                    findings.append({"type": "conflict", "field": "date" if key == "date" else "quantity",
                                     "doc_a": same[0]["doc_id"], "value_a": a, "doc_b": other["doc_id"], "value_b": b,
                                     "confidence": "high", "note": f"Two {DOC_NAMES[dtype]}s disagree on the {FIELD_NAMES[key]}"})
    dates = [(n, by[n]["doc_id"], by[n]["fields"].get("date")) for n in
             ("commercial_invoice", "bill_of_lading", "delivery_receipt") if n in by and by[n]["fields"].get("date")]
    for (n1, i1, d1), (n2, i2, d2) in zip(dates, dates[1:]):
        if d1 > d2:
            findings.append({"type": "conflict", "field": "date", "doc_a": i1, "value_a": d1, "doc_b": i2, "value_b": d2,
                             "confidence": "medium", "note": f"The {DOC_NAMES[n1]} is dated after the {DOC_NAMES[n2]}, which is out of order"})
    return findings, recon

def build_timeline(docs):
    ev = []
    for d in docs:
        dt = d["fields"].get("date")
        if not dt: continue
        formal = d["doc_type"] in FORMAL
        label = {"commercial_invoice": "Invoice issued", "bill_of_lading": "Goods shipped", "delivery_receipt": "Goods delivered",
                 "packing_list": "Packing list prepared", "damage_report": "Damage inspected by surveyor", "photos": "Damage photographed",
                 "email": "Consignee emailed about the delivery"}.get(d["doc_type"], "Event")
        e = {"date": dt, "event": f"{label} ({d['doc_id']})", "status": "confirmed" if formal else "unverified",
             "confidence": "high" if formal else "low", "source_document": d["doc_id"]}
        ev.append(e)
        if d["doc_type"] == "email" and re.search(r"water|leak|wet", d["text"], re.I):
            ev.append({"date": dt, "event": "Email suggests how the damage may have happened (not confirmed; needs a formal damage report)",
                       "status": "unverified", "confidence": "low", "source_document": d["doc_id"]})
    return sorted(ev, key=lambda e: e["date"])

def draft_questions(completeness, findings, mismatches, profile=None, shipper=None):
    qs = []
    for m in mismatches:
        qs.append({"about": m["doc_id"], "topic": "shipment_match", "question": f"Document {m['doc_id']} is for shipment {m['found']}, but this claim is for shipment {m['expected']}. Is this the right document, or does it belong to another claim?"})
    for c in completeness:
        if c["status"] == "missing":
            qs.append({"about": c["item"], "topic": c["item"], "question": f"Please send the {DOC_NAMES.get(c['item'], c['item'])}. The insurer requires {'them' if c['item'] == 'photos' else 'it'} for this claim."})
        elif c["status"] == "incomplete" and c.get("ambiguous_date") and c.get("missing_fields") == ["date"]:
            d1, d2 = c["ambiguous_date"].split("/")[:2]
            qs.append({"about": c["item"], "topic": "date", "question": f"The {DOC_NAMES.get(c['item'], c['item'])} ({c['source_document']}) "
                       f"gives the date as {c['ambiguous_date']}. Is that day {int(d1)} of month {int(d2)}, or day {int(d2)} of month {int(d1)}?"})
        elif c["status"] == "incomplete" and c.get("invalid_date") and c.get("missing_fields") == ["date"]:
            qs.append({"about": c["item"], "topic": "date", "question": f"The {DOC_NAMES.get(c['item'], c['item'])} ({c['source_document']}) "
                       f"gives the date as {c['invalid_date']}, which is not a real date. What is the correct date?"})
        elif c["status"] == "incomplete":
            qs.append({"about": c["item"], "topic": c["item"], "question": f"The {DOC_NAMES.get(c['item'], c['item'])} ({c['source_document']}) is missing some details ({', '.join(FIELD_NAMES.get(g, g) for g in c.get('missing_fields', []))}). Can you send a complete copy?"})
    for f in findings:
        if f["type"] == "conflict":
            qs.append({"about": f["field"], "topic": f["field"], "question": f"The {FIELD_NAMES.get(f['field'], f['field'])} does not match: {f['doc_a']} says {f['value_a']}, but {f['doc_b']} says {f['value_b']}. Which one is correct?"})
    gaps = set((profile or {}).get("recurring_gaps", {}).get(shipper, []))   # long-term memory, THIS shipper only
    for q in qs: q["recurring"] = q["about"] in gaps
    qs.sort(key=lambda q: 0 if q["recurring"] else 1)                      # stable sort: recurring gaps first
    for q in qs: q["basis"] = cite(q["question"] + " " + q["topic"].replace("_", " "), q["topic"])   # RAG
    return qs

FORBIDDEN = re.compile(
    r"\b(is covered|not covered|covered (?:under|by) the policy|falls? (?:within|under) the policy|will be paid|payout of"
    r"|at fault|liable|caused by|valid claim|claim is valid|is to blame|negligen\w*"
    r"|(?:is|are|was|were) responsible for (?:the )?(?:damage|loss)|reimburs\w*|compensat\w*"
    r"|(?:should|will|must) (?:be )?(?:pay|paid|settle)\w*|recommend (?:paying|payment|settling)"
    r"|(?:damage|loss) (?:was|is) (?:due to|because of|the result of)|settlement (?:of|amount))\b", re.I)

def guardrail_scan(text, names=()):
    """Reliability check: never make a cause/fault/coverage/payout statement.
    Party names (e.g. a shipper called 'Liable Freight Co') are masked first so they cannot trigger a false block."""
    for n in sorted({n for n in names if n}, key=len, reverse=True):
        text = text.replace(n, "[party]")
    return [m.group(0) for m in FORBIDDEN.finditer(text)]

def party_names(docs):
    return [d["fields"].get(k) for d in docs for k in ("shipper", "consignee", "signed", "surveyor") if d["fields"].get(k)]

def notice_deadline(docs, checklist):
    pod = next((d for d in docs if d["doc_type"] == "delivery_receipt"), None)
    win = next((r for r in checklist["requirements"] if r["doc_type"] == "filing_window"), None)
    if pod and win and pod["fields"].get("date"):
        try: d = datetime.strptime(pod["fields"]["date"], "%Y-%m-%d") + timedelta(days=win["days"])
        except ValueError: return None, None        # never crash the whole check on one bad date
        return d.strftime("%Y-%m-%d"), win["id"]
    return None, None

def assemble_packet(shipment_id, completeness, findings, mismatches, questions, recon, docs, checklist, notices=(), confirmed=()):
    unresolved = [f"{DOC_NAMES.get(c['item'], c['item']).capitalize()} {'are' if c['item'] == 'photos' else 'is'} {c['status']}"
                  for c in completeness if c["status"] != "present"]
    unresolved += [f"{FIELD_NAMES.get(f['field'], f['field']).capitalize()} does not match between {f['doc_a']} and {f['doc_b']}"
                   for f in findings if f["type"] == "conflict"]
    unresolved += [f"{m['doc_id']} is for shipment {m['found']}, not {m['expected']}" for m in mismatches]
    unresolved += [n["note"] for n in notices if n["kind"] == "instruction_like_text" and not n.get("reviewed")]  # a human must look first
    deadline, ref = notice_deadline(docs, checklist)
    return {"shipment_id": shipment_id,
            "claim_readiness": "ready for coordinator review" if not unresolved else "not ready",
            "unresolved_issues": unresolved, "quantity_reconciliation": recon,
            "notice_of_loss_due": deadline and f"{deadline} [{ref}]",
            "documents_referenced": [d["doc_id"] for d in docs],
            "coordinator_confirmations": [f"{m['doc_id']} lists shipment {m['found']}; coordinator confirmed it belongs to {m['expected']}"
                                          for m in confirmed]
                                         + [f"{n['doc_id']} contained instruction-like text; coordinator reviewed it"
                                            for n in notices if n.get("reviewed")],
            "guidance_cited": sorted({x["basis"]["kb_id"] for x in [*questions, *findings] if x.get("basis")}),
            "note": "CargoClaim checks and organizes the documents only. The insurer decides fault, coverage and payment."}
