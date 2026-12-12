"""End-to-end and unit tests. Run:  pytest -q
Every scenario runs on both engines (LangGraph and the built-in fallback) to prove they behave identically."""
import re, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import graph, tools  # noqa: E402

SAMPLES = ROOT / "data" / "samples"
def sample(name): return (SAMPLES / f"{name}.txt").read_text()
NO_MEMORY = {}

ENGINES = ["fallback"] + (["langgraph"] if graph.HAS_LANGGRAPH else [])

@pytest.fixture(params=ENGINES)
def run(request, monkeypatch):
    monkeypatch.setattr(graph, "HAS_LANGGRAPH", request.param == "langgraph")
    return lambda text, profile=NO_MEMORY: graph.run(text, profile=profile)

def status(out):  return {c["item"]: c["status"] for c in out["completeness"]}
def actions(out): return [t["action"] for t in out["trace"]]

# ---------------- the three conditional routes ----------------
def test_empty_input_responds_only(run):
    out = run("")
    assert out["outcome"] == "response_only"
    assert actions(out) == ["check_size() + parse_documents() + scan_injection()", "(no tool)"]

def test_wrong_shipment_blocks_and_asks(run):
    out = run(sample("bl4471_wrong_shipment"))
    assert out["outcome"] == "asked_user"
    assert out["packet"]["claim_readiness"].startswith("blocked")
    assert [m["doc_id"] for m in out["mismatches"]] == ["POD-7781"]
    assert "completeness" not in out                  # stopped before mixing evidence

def test_incomplete_claim_asks_questions(run):
    out = run(sample("bl4471_incomplete"))
    assert out["outcome"] == "packet_ready" and out["packet"]["claim_readiness"] == "not ready"
    st = status(out)
    assert st["packing_list"] == st["damage_report"] == st["photos"] == "missing"
    assert "email does not count" in next(c["note"] for c in out["completeness"] if c["item"] == "damage_report")
    assert "draft_questions() + retrieve()" in actions(out) and len(out["questions"]) == 3

def test_complete_claim_skips_questions(run):
    out = run(sample("bl4471_complete"))
    assert out["packet"]["claim_readiness"] == "ready for coordinator review"
    assert "draft_questions() + retrieve()" not in actions(out)
    assert out["recon"] == {"shipped": 50, "received_in_good_order": 46, "damaged": 4, "lost": 0, "is_shortage": False}

def test_shortage_reconciles(run):
    out = run(sample("shortage_gl7788"))
    assert out["recon"]["is_shortage"] and out["recon"]["lost"] == 3
    assert out["packet"]["claim_readiness"] == "ready for coordinator review"

# ---------------- use case 2: add a document later ----------------
def test_adding_document_resolves_gap(run):
    pl = re.search(r"---\s*Packing List.*?(?=\n---|\Z)", sample("bl4471_complete"), re.S).group(0)
    before = run(sample("bl4471_incomplete"))
    after = run(sample("bl4471_incomplete") + "\n" + pl)
    assert status(before)["packing_list"] == "missing" and status(after)["packing_list"] == "present"
    assert len(after["questions"]) == len(before["questions"]) - 1

# ---------------- long-term memory ----------------
def test_memory_is_scoped_to_shipper(run):
    for shipper, expect_recurring in (("Acme Exports", True), ("Someone Else", False)):
        out = run(sample("bl4471_incomplete"), {"recurring_gaps": {shipper: ["photos"]}})
        assert out["shipper"] == "Acme Exports"
        first = out["questions"][0]
        assert (first["about"] == "photos" and first["recurring"]) == expect_recurring

# ---------------- guardrails & tools ----------------
@pytest.mark.parametrize("name", ["bl4471_incomplete", "bl4471_complete", "shortage_gl7788"])
def test_outputs_pass_guardrail(run, name):
    assert run(sample(name))["guardrail_hits"] == []

def test_guardrail_catches_decisions():
    assert tools.guardrail_scan("The carrier is at fault and the claim is valid") == ["at fault", "claim is valid"]

def test_unknown_insurer_is_rejected():
    with pytest.raises(ValueError, match="Unknown insurer"):
        tools.load_checklist("no_such_insurer")

def test_engines_agree():
    if not graph.HAS_LANGGRAPH: pytest.skip("langgraph not installed")
    keys = ("outcome", "completeness", "findings", "timeline", "questions", "packet")
    for f in SAMPLES.glob("*.txt"):
        lg = graph.run(f.read_text(), profile=NO_MEMORY)
        fb = graph._run_simple({"raw_text": f.read_text(), "trace": [], "profile": NO_MEMORY})
        assert {k: lg.get(k) for k in keys} == {k: fb.get(k) for k in keys}, f.name

# ---------------- RAG: guidance retrieval ----------------
@pytest.mark.parametrize("query,expected", [
    ("consignee emailed that the tiles were wet, is that enough without a surveyor?", "KB-G05"),
    ("counts do not add up: shipped vs received good, damaged and lost cartons", "KB-G07"),
    ("one document has a different shipment ID, could be misfiled", "KB-G09"),
    ("how many days after delivery do we have to give written notice?", "KB-G10"),
    ("photos should show labels and shipping marks", "KB-G06"),
])
def test_retrieval_without_topic_filter(query, expected):
    assert tools.retrieve(query, k=1)[0]["id"] == expected       # pure ranking, no metadata help

def test_retrieval_irrelevant_query_returns_nothing():
    assert tools.retrieve("zebra xylophone quantum", k=3) == []

def test_every_question_and_finding_cites_guidance(run):
    out = run(sample("bl4471_incomplete"))
    assert [q["basis"]["kb_id"] for q in out["questions"]] == ["KB-G02", "KB-G05", "KB-G06"]
    assert [f["basis"]["kb_id"] for f in out["findings"]] == ["KB-G07"]
    assert out["packet"]["guidance_cited"] == ["KB-G02", "KB-G05", "KB-G06", "KB-G07"]
    assert run(sample("bl4471_wrong_shipment"))["questions"][0]["basis"]["kb_id"] == "KB-G09"

def test_date_conflict_cites_date_rule(run):
    text = sample("bl4471_complete").replace("Date: 1 March 2026", "Date: 9 March 2026", 1)   # invoice after ship date
    out = run(text)
    conflict = next(f for f in out["findings"] if f["field"] == "date")
    assert conflict["basis"]["kb_id"] == "KB-G08"
    assert out["packet"]["claim_readiness"] == "not ready"

def test_knowledge_base_passes_guardrail():
    for c in tools.load_kb(): assert tools.guardrail_scan(c["text"]) == [], c["id"]

# ---------------- multiple insurers (exact checklist lookup) ----------------
def test_each_insurer_applies_its_own_checklist():
    text = sample("bl4471_incomplete")
    res = {i: graph.run(text, insurer_id=i, profile=NO_MEMORY) for i in tools.CHECKLISTS}
    items = {i: {c["item"] for c in o["completeness"]} for i, o in res.items()}
    assert "packing_list" in items["atlas_marine"] and "packing_list" not in items["bluewater_mutual"]
    assert "photos" not in items["keel_compass"]
    due = {i: o["packet"]["notice_of_loss_due"][:10] for i, o in res.items()}
    assert due == {"atlas_marine": "2026-04-10", "bluewater_mutual": "2026-03-25", "keel_compass": "2026-05-10"}

def test_complete_bundle_ready_for_every_insurer():
    for i in tools.CHECKLISTS:
        assert graph.run(sample("bl4471_complete"), insurer_id=i, profile=NO_MEMORY)["packet"]["claim_readiness"].startswith("ready")
