import json

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from agents.claims_agent import api, claim_agent, direct, harness, tools
from agents.claims_agent.tests.stubs import approve, call, decide, endless, stub
from api import db
from api.tests.prompt_library import shipped
from api.tests.tokens import DANA

LINES = [
    {"description": "Airport hotel", "amount": 245.0, "kind": "hotel", "nights": 1},
    {"description": "Dinner and breakfast", "amount": 95.0, "kind": "expense"},
    {"description": "Taxis", "amount": 80.0, "kind": "expense"},
]
CALCULATE = call("calculate_payout", benefit="trip_delay", lines=LINES)
APPROVE_1001 = approve(
    "CLM-1001",
    420.0,
    "The flight was canceled and the costs are covered.",
    "Section 3, Trip Delay",
)
APPROVE_1003 = approve(
    "CLM-1003",
    3750.0,
    "The emergency treatment is covered, less the deductible.",
    "Section 7, Emergency Medical",
)
TOOLS = [
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "lookup_term",
    "describe_fields",
    "get_plan",
    "get_claim_rules",
    "search_reference_data",
    "search_documents",
    "read_section",
]


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def steps(client, claim_id):
    return client.get(f"/api/claims/{claim_id}/steps", headers=DANA).json()


def saved(claim):
    """The claim's thread as a new process would find it."""
    thread_id = claim["thread_id"]
    graph = claim_agent.graph(claim["claim_id"], thread_id, None, stub())
    return harness.saved(graph, harness.config(thread_id))


def unavailable():
    return RuntimeError("The model provider is unavailable")


def once(error, matches):
    """Wrap a function so that it raises the error once, after the call it matches."""

    def wrap(function):
        raised = []

        def wrapped(*args):
            result = function(*args)
            if not raised and matches(*args):
                raised.append(True)
                raise error
            return result

        return wrapped

    return wrap


def test_a_claim_is_read_worked_out_decided_and_paid(client):
    model = stub(
        call("get_claim"),
        call("get_policy"),
        call("get_claim_history"),
        call("read_section", document="policy_wording", number=3),
        call("read_section", document="claims_manual", number=9),
        CALCULATE,
        decide("approve", 420.0),
    )
    line = claim_agent.work_claim("CLM-1001", None, model)

    assert line == "CLM-1001  decided  approve  $420.00  Section 3, Trip Delay"
    claim = get(client, "CLM-1001")
    assert claim["paid_amount"] == 420.0
    names = [*TOOLS[:3], "read_section", "read_section", *TOOLS[3:5]]
    expected = [
        (kind, name)
        for name in names
        for kind in ("tool_call", "lookup" if name == "read_section" else "tool_result")
    ]
    found = steps(client, "CLM-1001")
    assert [(s["kind"], s["name"]) for s in found] == [
        ("message", "security_check"),
        *expected,
        ("tool_call", "pay_claim"),
        ("tool_result", "pay_claim"),
    ]
    assert "## 3. Trip Delay" in found[8]["content"]
    assert json.loads(found[12]["content"])["payout"] == 420.0
    assert saved(claim).next == ()
    assert model.bound[0]["tools"] == TOOLS


def test_the_instructions_leave_the_payment_to_the_system():
    assert "pay_claim" not in shipped("claim")


def test_the_system_prompt_holds_the_instructions_and_the_contents_only(client):
    model = stub(AIMessage(content="Done."))
    claim_agent.work_claim("CLM-1001", None, model)
    system = model.received[0][0]
    assert isinstance(system, SystemMessage)
    instructions = client.get("/api/configuration/current").json()["instructions"]
    assert instructions in system.text
    assert "9. Repeat claims" in system.text
    assert "Wild animals" in system.text
    assert "## The policy wording: `policy_wording`" in system.text
    assert "## The claims manual: `claims_manual`" in system.text
    assert "third claim within any 12 month period" not in system.text


def test_an_approval_over_the_limit_pauses_before_the_payment(client):
    line = claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    assert line == (
        "CLM-1003  waiting for sign-off  approve  $3,750.00"
        "  Section 7, Emergency Medical"
    )
    claim = get(client, "CLM-1003")
    assert claim["status"] == "awaiting_sign_off"
    assert claim["paid_amount"] is None
    assert len(saved(claim).interrupts) == 1


def test_the_graph_follows_the_backends_limit(client, monkeypatch):
    load = db.load
    higher = {"payout_approval_limit": 5000.0}
    monkeypatch.setattr(
        db,
        "load",
        lambda name: {**load(name), **higher} if name == "company.json" else load(name),
    )
    db.seed()
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    claim = get(client, "CLM-1003")
    assert claim["status"] == "decided"
    assert claim["paid_amount"] == 3750.0


def test_resuming_without_a_sign_off_waits_again(client):
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    thread_id = get(client, "CLM-1003")["thread_id"]
    graph = claim_agent.graph("CLM-1003", thread_id, None, stub())
    settings = harness.config(thread_id)
    answer = {"handler": "Nobody", "signed_off_at": "2026-12-05T11:37:00+00:00"}
    harness.resume(graph, answer, settings)
    claim = get(client, "CLM-1003")
    assert (claim["status"], claim["paid_amount"]) == ("awaiting_sign_off", None)
    assert saved(claim).next == ("wait",)


def test_a_claim_signed_off_with_nothing_saved_is_not_worked_again(client):
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    thread_id = get(client, "CLM-1003")["thread_id"]
    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    harness.checkpointer().delete_thread(thread_id)
    line = claim_agent.work_claim("CLM-1003", None, stub())
    assert line.endswith("(already worked)")


def test_a_sign_off_just_before_the_pause_is_saved_ends_the_work(
    client, before_the_pause
):
    before_the_pause(lambda: client.post("/api/claims/CLM-1003/sign-off", headers=DANA))
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    claim = get(client, "CLM-1003")
    assert (claim["status"], claim["paid_amount"]) == ("decided", 3750.0)
    assert saved(claim).next == ()
    assert steps(client, "CLM-1003")[-1]["name"] == "sign_off"


def test_a_thread_stopped_just_before_its_pause_goes_on_to_the_sign_off(
    client, before_the_pause
):
    def stop():
        raise KeyboardInterrupt

    before_the_pause(stop)
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    waiting = saved(get(client, "CLM-1003"))
    assert (waiting.next, waiting.interrupts) == (("wait",), ())

    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    claim_agent.work_claim("CLM-1003", None, stub())
    claim = get(client, "CLM-1003")
    assert saved(claim).next == ()
    assert steps(client, "CLM-1003")[-1]["name"] == "sign_off"


def test_a_claim_stopped_partway_carries_on_from_its_last_step(client):
    stopped = stub(
        call("get_claim"),
        call("get_policy"),
        KeyboardInterrupt(),
    )
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim("CLM-1001", None, stopped)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failures"]) == ("in_progress", 0)

    model = stub(APPROVE_1001)
    line = claim_agent.work_claim("CLM-1001", None, model)
    assert line.startswith("CLM-1001  decided  approve  $420.00")
    results = [m.name for m in model.received[0] if isinstance(m, ToolMessage)]
    assert results == ["get_claim", "get_policy"]
    after = get(client, "CLM-1001")
    assert (after["thread_id"], after["failures"]) == (claim["thread_id"], 0)
    calls = [s["name"] for s in steps(client, "CLM-1001") if s["kind"] == "tool_call"]
    assert calls.count("get_claim") == 1
    assert calls.count("record_decision") == 1


def test_a_decision_sent_again_after_a_stop_counts_as_done(client, monkeypatch):
    decision = lambda method, path, body=None: path.endswith("/decision")  # noqa: E731
    stopped = once(KeyboardInterrupt(), decision)(api.request)
    monkeypatch.setattr(api, "request", stopped)
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    decided = get(client, "CLM-1001")
    assert (decided["status"], decided["paid_amount"]) == ("decided", None)

    line = claim_agent.work_claim("CLM-1001", None, stub())
    assert line == "CLM-1001  decided  approve  $420.00  Section 3, Trip Delay"
    claim = get(client, "CLM-1001")
    assert claim["decided_at"] == decided["decided_at"]
    assert claim["paid_amount"] == 420.0


def test_a_claim_stopped_before_its_payment_is_paid_once(client, monkeypatch):
    request = api.request

    def stop_first(method, path, body=None):
        if path.endswith("/payment") and not stopped:
            stopped.append(True)
            raise KeyboardInterrupt
        return request(method, path, body)

    stopped = []
    monkeypatch.setattr(api, "request", stop_first)
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    assert get(client, "CLM-1001")["paid_amount"] is None

    model = stub()
    claim_agent.work_claim("CLM-1001", None, model)
    assert model.received == []
    assert get(client, "CLM-1001")["paid_amount"] == 420.0
    names = [s["name"] for s in steps(client, "CLM-1001") if s["kind"] == "tool_result"]
    assert names.count("pay_claim") == 1


def test_a_claim_that_fails_starts_afresh_on_a_new_thread(client):
    line = claim_agent.work_claim(
        "CLM-1001", None, stub(call("get_claim"), unavailable())
    )
    assert line == (
        "CLM-1001  waiting  failed, back in the queue:"
        " RuntimeError: The model provider is unavailable"
    )
    first = get(client, "CLM-1001")
    assert (first["status"], first["failures"]) == ("waiting", 1)

    model = stub(APPROVE_1001)
    claim_agent.work_claim("CLM-1001", None, model)
    assert [type(m) for m in model.received[0]] == [SystemMessage, HumanMessage]
    claim = get(client, "CLM-1001")
    assert claim["thread_id"] != first["thread_id"]
    assert (claim["status"], claim["failures"]) == ("decided", 1)


def test_a_claim_that_fails_twice_is_left_for_a_handler(client):
    claim_agent.work_claim("CLM-1001", None, stub(unavailable()))
    line = claim_agent.work_claim("CLM-1001", None, stub(unavailable()))
    assert line.startswith("CLM-1001  left for a handler  failed twice:")
    kinds = [s["kind"] for s in steps(client, "CLM-1001")]
    assert kinds == ["message", "error"] * 2


def test_finishing_without_a_decision_is_a_failure(client):
    model = stub(AIMessage(content="I am not sure what to do."))
    line = claim_agent.work_claim("CLM-1001", None, model)
    assert line.endswith("back in the queue: The agent finished without a decision")


def test_a_tool_that_raises_or_a_refusal_comes_back_to_the_model(client, monkeypatch):
    request = api.request

    def flaky(method, path, body=None):
        if path.startswith("/api/policies/POL"):
            raise httpx.ReadTimeout("The backend took too long")
        return request(method, path, body)

    monkeypatch.setattr(api, "request", flaky)
    too_much = approve("CLM-1001", 500.0)
    model = stub(call("get_policy"), too_much, APPROVE_1001)
    claim_agent.work_claim("CLM-1001", None, model)

    assert get(client, "CLM-1001")["status"] == "decided"
    results = [s["content"] for s in steps(client, "CLM-1001")]
    assert results[2] == (
        "Error: get_policy failed with ReadTimeout: The backend took too long"
    )
    assert json.loads(results[6]) == {
        "by": "the app",
        "reason": "An approval can't pay more than the amount claimed, $420.00",
    }


def test_a_decision_with_no_calculation_is_refused_and_put_right(client):
    model = stub(decide("approve", 420.0), APPROVE_1001)
    claim_agent.work_claim("CLM-1001", None, model)

    told = model.received[1][-1]
    assert isinstance(told, ToolMessage)
    assert told.status == "error"
    assert told.text.startswith("Error: refused by the app: Claims manual section 14")
    found = [(s["kind"], s["name"]) for s in steps(client, "CLM-1001")]
    assert found[1:7] == [
        ("tool_call", "record_decision"),
        ("refusal", "record_decision"),
        ("tool_call", "calculate_payout"),
        ("tool_call", "record_decision"),
        ("tool_result", "calculate_payout"),
        ("tool_result", "record_decision"),
    ]
    claim = get(client, "CLM-1001")
    assert (claim["payout"], claim["paid_amount"]) == (420.0, 420.0)


def test_the_agent_says_who_made_the_decision_and_the_model_doesnt(client):
    claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    assert get(client, "CLM-1001")["decided_by"] == "UnderCover Agent, version 1"
    claim = api.get_claim("CLM-1001")
    named = {t.name: t for t in tools.claim_tools(claim, direct, "The maker")}
    inputs = named["record_decision"].get_input_jsonschema()["properties"]
    assert set(inputs) == {"decision", "payout", "reason", "section"}


def test_a_model_that_loops_is_stopped_at_30_model_calls(client):
    model = endless(call("get_claim"))
    line = claim_agent.work_claim("CLM-1001", None, model)
    assert "failed, back in the queue: ModelCallLimitExceeded" in line
    assert len(model.received) == claim_agent.MODEL_CALL_LIMIT == 30
    assert saved(get(client, "CLM-1001")).values["model_calls"] == 30


def test_a_worked_claim_is_not_worked_again(client):
    claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    model = stub(unavailable())
    line = claim_agent.work_claim("CLM-1001", None, model)
    assert line.endswith("(already worked)")
    assert model.received == []
