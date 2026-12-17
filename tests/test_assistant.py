"""Desk assistant: the tools are tested directly; Gemini is replaced by a scripted fake that calls tools and then answers."""
import json, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import assistant, config, resilience  # noqa: E402

DESK = [
    {"claim": "bl4471_incomplete", "shipment": "BL-4471", "shipper": "Acme Exports", "consignee": "Harbor Supply Co",
     "goods": "50 cartons, ceramic tiles", "status": "Waiting on customer", "notice_due": "2026-04-10", "days_left": 2,
     "next_step": "Send 2 requests to the customer", "missing_documents": ["packing list", "photos"], "open_requests_to_customer": ["Please send the packing list."]},
    {"claim": "bl4471_complete", "shipment": "BL-4471", "shipper": "Acme Exports", "consignee": "Harbor Supply Co",
     "goods": "50 cartons, ceramic tiles", "status": "Ready to file", "notice_due": "2026-04-10", "days_left": 2, "next_step": "File with the insurer"},
    {"claim": "glassworks_ff9120", "shipment": "FF-9120", "shipper": "Lindqvist Glassworks AB", "consignee": "Bayview Home Goods",
     "goods": "120 ctns, glass tableware", "status": "Waiting on customer", "notice_due": "2026-04-18", "days_left": 10,
     "next_step": "Send 1 request to the customer"},
    {"claim": "bl4471_wrong_shipment", "shipment": "BL-4471", "status": "On hold", "notice_due": None, "days_left": None, "next_step": "Resolve"},
]


# ---------------------------------------------------------------- tools (no model)
def test_find_claims_matches_shipment_shipper_and_spacing():
    assert assistant.find_claims(DESK, "ff-9120")["count"] == 1
    assert assistant.find_claims(DESK, "lindqvist")["matches"][0]["claim"] == "glassworks_ff9120"
    assert assistant.find_claims(DESK, "")["count"] == 4
    assert assistant.find_claims(DESK, "nothing like this")["count"] == 0

def test_details_by_claim_id_or_unique_shipment():
    assert assistant.get_claim_details(DESK, "FF-9120")["claim"] == "glassworks_ff9120"
    assert assistant.get_claim_details(DESK, "bl4471_incomplete")["missing_documents"] == ["packing list", "photos"]
    amb = assistant.get_claim_details(DESK, "BL-4471")
    assert "several claims" in amb["error"] and len(amb["claims"]) == 3              # ask which one, never pick
    assert "no claim" in assistant.get_claim_details(DESK, "XX-1")["error"]

def test_list_claims_filters_and_sorts_by_deadline():
    r = assistant.list_claims(DESK, status="Waiting on customer")
    assert [c["claim"] for c in r["claims"]] == ["bl4471_incomplete", "glassworks_ff9120"]
    assert [c["claim"] for c in assistant.list_claims(DESK, due_within_days=7)["claims"]] == ["bl4471_incomplete", "bl4471_complete"]
    assert assistant.list_claims(DESK)["count"] == 4

def test_tool_results_never_carry_document_text():
    assert all("text" not in c for c in assistant.find_claims(DESK, "")["matches"])

def test_unknown_tool_and_bad_arguments_return_errors_not_exceptions():
    assert "unknown tool" in assistant.run_tool(DESK, "delete_claim", {})["error"]
    assert "validation error" in assistant.run_tool(DESK, "list_claims", {"due_within_days": "soon"})["error"]
    assert assistant.run_tool(DESK, "find_claims", {"query": "ff", "drop_table": 1})["count"] == 1   # unknown args ignored
    assert assistant.run_tool(DESK, "list_claims", {"status": "Deleted"})["error"]                  # outside the enum


# ---------------------------------------------------------------- the MCP layer (assistant = MCP client)
def test_desk_mcp_server_advertises_three_read_only_tools():
    t = {x.name: x for x in assistant.list_tools(DESK)}
    assert set(t) == {"find_claims", "get_claim_details", "list_claims"}
    assert all(x.annotations.readOnlyHint and not x.annotations.destructiveHint for x in t.values())
    assert t["list_claims"].inputSchema["properties"]["status"]["enum"][0] == "any"

def test_tool_calls_go_through_mcp_and_match_the_direct_functions():
    assert assistant.run_tool(DESK, "get_claim_details", {"claim": "FF-9120"}) == assistant.get_claim_details(DESK, "FF-9120")
    assert assistant.run_tool(DESK, "list_claims", {"due_within_days": 7}) == assistant.list_claims(DESK, due_within_days=7)

def test_gemini_declarations_are_built_from_mcp_tools_list():
    d = {f["name"]: f for f in assistant._declarations(assistant.list_tools(DESK))[0]["functionDeclarations"]}
    assert d["find_claims"]["parameters"] == {"type": "OBJECT", "properties": {"query": {"type": "STRING"}}, "required": ["query"]}
    assert d["list_claims"]["parameters"]["properties"]["due_within_days"] == {"type": "INTEGER"}       # Optional[int] -> INTEGER
    assert "Waiting on customer" in d["list_claims"]["parameters"]["properties"]["status"]["enum"]
    assert d["get_claim_details"]["description"].startswith("Full status of one claim")


# ---------------------------------------------------------------- the conversation (scripted fake model)
class _Resp:
    def __init__(self, content): self.content, self.status_code = content, 200
    def raise_for_status(self): pass
    def json(self): return {"candidates": [{"content": self.content}]}


@pytest.fixture
def model(monkeypatch):
    import requests
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(assistant, "BREAKER", resilience.CircuitBreaker(threshold=2, cooldown=60))
    monkeypatch.setattr(config, "LLM_MAX_RETRIES", 0)

    def script(*turns):
        sent, it = [], iter(turns)
        def post(url, json=None, headers=None, **k):
            sent.append(json); t = next(it)
            if isinstance(t, Exception): raise t
            return _Resp(t)
        monkeypatch.setattr(requests, "post", post)
        return sent
    return script

call = lambda name, **args: {"role": "model", "parts": [{"functionCall": {"name": name, "args": args}, "thoughtSignature": "sig"}]}
say = lambda text: {"role": "model", "parts": [{"text": text}]}


def test_answers_from_a_tool_result(model):
    sent = model(call("get_claim_details", claim="FF-9120"), say("FF-9120 is waiting on the customer; the notice is due in 10 days."))
    r = assistant.answer("What is the status of FF-9120?", DESK, "2026-04-08")
    assert r["status"] == "ok" and "FF-9120" in r["answer"] and r["sources"] == ["glassworks_ff9120"]
    assert r["tools"] == ["get_claim_details"]
    second = sent[1]["contents"]
    assert second[1]["parts"][0]["thoughtSignature"] == "sig"                         # model turn sent back unchanged
    assert second[2]["parts"][0]["functionResponse"]["response"]["result"]["status"] == "Waiting on customer"
    assert "2026-04-08" in sent[0]["systemInstruction"]["parts"][0]["text"]
    names = [f["name"] for f in sent[0]["tools"][0]["functionDeclarations"]]                  # discovered over MCP
    assert sorted(names) == ["find_claims", "get_claim_details", "list_claims"]

def test_fault_or_payment_wording_is_withheld(model):
    model(call("find_claims", query="BL-4471"), say("BL-4471 is a valid claim and the carrier is liable."))
    r = assistant.answer("Who is at fault for BL-4471?", DESK, "2026-04-08")
    assert r["status"] == "withheld" and r["answer"] == ""

def test_off_without_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert assistant.answer("status of FF-9120?", DESK, "2026-04-08")["status"] == "off"

def test_empty_and_overlong_questions_make_no_call(model):
    sent = model()
    assert assistant.answer("   ", DESK, "x")["status"] == "empty"
    assert assistant.answer("x" * 301, DESK, "x")["status"] == "too_long"
    assert sent == []

def test_model_failure_is_reported_not_raised(model):
    model(ConnectionError("down"))
    assert assistant.answer("status of FF-9120?", DESK, "2026-04-08")["status"] == "error"

def test_tool_loop_is_bounded(model):
    sent = model(*[call("list_claims")] * 10)
    r = assistant.answer("loop forever", DESK, "2026-04-08")
    assert r["status"] == "no_answer" and len(sent) == assistant.MAX_ROUNDS + 1

def test_party_named_like_a_forbidden_word_is_not_blocked(model):
    desk = [{**DESK[2], "shipper": "Liable Freight Co"}]
    model(call("find_claims", query="FF-9120"), say("FF-9120 from Liable Freight Co is waiting on the customer."))
    assert assistant.answer("FF-9120?", desk, "2026-04-08")["status"] == "ok"

def test_rate_limit_is_reported_as_busy_and_does_not_trip_the_breaker(model):
    class Busy:
        status_code = 429
        def raise_for_status(self):
            e = RuntimeError("429"); e.response = self; raise e
    import requests
    model()
    requests.post = lambda *a, **k: Busy()
    for _ in range(3): assert assistant.answer("FF-9120?", DESK, "2026-04-08")["status"] == "busy"
    assert assistant.BREAKER.state == "closed"


# ---------------------------------------------------------------- facts in the answer must come from the tools
def test_invented_deadline_for_an_on_hold_claim_is_withheld(model):
    """Regression: asked why an on-hold claim was on hold, the live model once invented '2026-05-15 (37 days left)'."""
    model(call("get_claim_details", claim="bl4471_wrong_shipment"),
          say("BL-4471 is on hold. The notice of loss is due on 2026-05-15 (37 days left)."))
    r = assistant.answer("Why is BL-4471 on hold?", DESK, "2026-04-08")
    assert r["status"] == "unverified" and r["answer"] == "" and r["unsupported"] == ["2026-05-15", "37 days"]

def test_on_hold_claims_say_why_there_is_no_deadline():
    d = assistant.get_claim_details(DESK, "bl4471_wrong_shipment")
    assert d["notice_due"] is None and "on hold" in d["deadline_note"].lower()

def test_dates_and_day_counts_from_the_tools_pass_in_any_format(model):
    model(call("get_claim_details", claim="FF-9120"),
          say("FF-9120 is waiting on the customer; the notice is due on 18 April 2026 (April 18), in 10 days."))
    assert assistant.answer("When is FF-9120 due?", DESK, "2026-04-08")["status"] == "ok"
    model(call("list_claims", due_within_days=7), say("Two BL-4471 claims are due within 7 days, with 2 days left."))
    assert assistant.answer("What is due in the next 7 days?", DESK, "2026-04-08")["status"] == "ok"

def test_a_date_from_another_claim_is_not_enough(model):
    model(call("get_claim_details", claim="FF-9120"), say("FF-9120 is due on 2026-04-10."))     # BL-4471's date
    assert assistant.answer("When is FF-9120 due?", DESK, "2026-04-08")["status"] == "unverified"

def test_answers_the_live_model_gave_on_13_dec_pass_unchanged(model):
    model(call("list_claims", due_within_days=7),
          say("Claim BL-4471 (ID: bl4471_incomplete) and claim BL-4471 (ID: bl4471_complete) are due within 7 days, with 2 days left."))
    assert assistant.answer("Which claims are due this week?", DESK, "2026-04-08")["status"] == "ok"
    model(call("find_claims", query="FF-9120"), call("get_claim_details", claim="glassworks_ff9120"),
          say("Shipment FF-9120 is currently waiting on the customer. The notice of loss deadline is 2026-04-18."))
    assert assistant.answer("What is still needed on FF-9120?", DESK, "2026-04-08")["status"] == "ok"
