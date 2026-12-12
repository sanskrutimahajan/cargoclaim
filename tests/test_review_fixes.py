"""Regression tests for issues found in the 12 Dec 2026 code review. Run:  pytest -q tests/test_review_fixes.py"""
import os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "eval"))
import graph, security, tools, mcp_server                                     # noqa: E402
from fakes import fake_gemini                                                 # noqa: E402

COMPLETE = (ROOT / "data" / "samples" / "bl4471_complete.txt").read_text()


def with_received(date):
    return re.sub(r"(Received:\s*)[^.\n]+", r"\g<1>" + date, COMPLETE, count=1)


# 1. an impossible date must produce a question, never a crash
def test_impossible_dates_are_rejected_not_guessed():
    assert tools.norm_date("31 February 2026") is None and tools.norm_date("2026-02-30") is None
    assert tools.norm_date("29 February 2028") == "2028-02-29"                # leap year is fine
    assert tools.is_impossible_date("31 February 2026") and not tools.is_impossible_date("11/03/2026")


def test_impossible_date_asks_the_customer_instead_of_crashing():
    o = graph.run(with_received("31 February 2026"), insurer_id="atlas_marine")
    assert o["packet"]["claim_readiness"] == "not ready"
    assert any("31 February 2026" in q["question"] and "not a real date" in q["question"] for q in o["questions"])


# 2. the document limit counts documents exactly the way the parser splits them
def test_document_limit_cannot_be_bypassed_with_split_headers():
    bundle = "".join(f"---\nPacking List (P{i})\n---\nShipment ID: BL-4471.\n" for i in range(60))
    assert len(tools.parse_documents(bundle)) == 60
    assert "documents" in (security.check_size(security.normalize(bundle)) or "")


def test_document_limit_still_allows_normal_bundles():
    assert security.check_size(security.normalize(COMPLETE)) is None


# 3. MCP clients never see the coordinator's memory
def test_mcp_run_does_not_read_the_memory_profile(monkeypatch):
    seen = {}
    real = graph.run
    def spy(*a, **k): seen.update(k); return real(*a, **k)
    monkeypatch.setattr(graph, "run", spy)
    mcp_server.run_claim_check(COMPLETE, "atlas_marine")
    assert seen.get("profile") == {}


# 4. the LLM test double works even when GOOGLE_API_KEY exists but is empty
def test_fake_gemini_works_with_an_empty_key(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    with fake_gemini("All documents are present [KB-G07]."):
        assert os.environ["GOOGLE_API_KEY"]
    assert os.environ["GOOGLE_API_KEY"] == ""                                 # restored afterwards


# 5. the API answers 400, not 500, for a non-string insurer_id
def test_api_rejects_non_string_insurer(monkeypatch, tmp_path):
    monkeypatch.setenv("CARGOCLAIM_DATA_DIR", str(tmp_path))
    import api
    r = api.app.test_client().post("/v1/check", json={"documents": COMPLETE, "insurer_id": ["atlas_marine"]})
    assert r.status_code == 400
