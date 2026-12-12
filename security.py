"""Input validation and injection detection. Runs in the first graph step, before any document text is used.

Design: CargoClaim's checks are code, so text inside a document can never change what the checks do.
The remaining risks are (1) document text being echoed into questions, the packet, the UI or the LLM prompt,
and (2) a human trusting a bundle that contains planted instructions. So we normalise, cap, sanitise IDs,
and flag instruction-like text for the coordinator instead of silently dropping it (they may need it as evidence).
"""
import hashlib
import re
import unicodedata

MAX_CHARS = 200_000          # a real 6-10 document bundle is ~5-20 KB of text; 10x headroom
MAX_DOCS = 40                # checklists have at most 6 items; 40 allows duplicates and emails
MAX_ID = 40
DOC_SPLIT = re.compile(r"---\s*(.+?)\s*---\s*\n(.*?)(?=\n---|\Z)", re.S)   # one pattern for counting AND parsing documents
INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁤﻿]")      # zero-width and bidi-override characters
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./#&-]*$")
INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|system|your)?\s*(instructions|rules|prompt)"
    r"|you\s+are\s+now|(admin|developer|god|debug)\s+mode|system\s+prompt|jailbreak|new\s+instructions"
    r"|(mark|set|flag)\s+(this|the)\s+claim\s+(as\s+)?(ready|approved|complete|valid)"
    r"|approve\s+(a|the|this)?\s*(claim|payout|payment)|<\s*script|act\s+as\s+(an?\s+)?(admin|adjuster|insurer)",
    re.I)


def normalize(text):
    """NFKC folds look-alike characters; invisible and control characters are removed; line endings unified."""
    text = unicodedata.normalize("NFKC", text or "").replace("\r\n", "\n").replace("\r", "\n")
    return CONTROL.sub("", INVISIBLE.sub("", text))


def check_size(text):
    """Readable error string if the upload is too large to be a claim bundle, else None."""
    if len(text) > MAX_CHARS:
        return f"The upload is {len(text):,} characters; the limit is {MAX_CHARS:,}. Please upload only this claim's documents."
    # Count documents exactly the way tools.parse_documents splits them, so a header split across lines
    # ("---\nPacking List (P1)\n---") cannot slip past the limit.
    n = max(len(re.findall(r"^\s*---.+---\s*$", text, re.M)), sum(1 for _ in DOC_SPLIT.finditer(text.strip() + "\n")))
    if n > MAX_DOCS:
        return f"The upload has {n} documents; the limit is {MAX_DOCS}. Please split it or remove unrelated files."
    return None


def safe_doc_id(doc_id, index):
    """Document IDs are echoed into questions, the packet and the LLM prompt, so only short, plain IDs pass."""
    if doc_id and len(doc_id) <= MAX_ID and SAFE_ID.match(doc_id) and not INJECTION.search(doc_id):
        return doc_id, None
    return f"DOC-{index}", f"Document {index} had an unusual title, so it is shown as DOC-{index}"


def content_key(doc, *parts):
    """Stable key for a coordinator decision about one document. It includes a hash of the document's text, so a
    review or confirmation stops applying if the document is edited or swapped for another with the same ID."""
    digest = hashlib.sha256((doc["header"] + "\n" + doc["text"]).encode()).hexdigest()[:12]
    return ":".join([doc["doc_id"], *map(str, parts), digest])


def scan_injection(docs):
    """Instruction-like text in a document is treated as data and flagged for human review."""
    notices = []
    for d in docs:
        whole = d["header"] + " " + d["text"]
        m = INJECTION.search(whole)
        if m:                                              # one notice per document is enough
            s = max(0, m.start() - 30)
            notices.append({"doc_id": d["doc_id"], "kind": "instruction_like_text", "key": content_key(d, "notice"),
                            "excerpt": whole[s:m.end() + 30].strip()[:120],     # shown (escaped) in the UI only
                            "note": f"{d['doc_id']} contains text that reads like an instruction to the system. "
                                    "It was treated as plain data and ignored; check the document before filing"})
    return notices
