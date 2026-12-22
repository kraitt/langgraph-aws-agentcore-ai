"""The Copilot's loop: its lookups as cards, the handler's sign-in on every request and
never saved, refusals, its limit, a turn stopped partway, and the sign-in checked."""

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from agents.claims_agent import api
from agents.copilot_agent import api as copilot_api
from agents.copilot_agent import graph, harness, mcp_client, tools, turns
from agents.copilot_agent.tests.conversing import (
    DANA,
    MARCUS,
    ask,
    last_turn,
    leaves,
    start,
)
from agents.copilot_agent.tests.stand_in import CONTEXT, URL, Gateway
from agents.copilot_agent.tests.stubs import call, costing, endless, stub
from api import store
from api.main import app
from api.tests import tokens

ANSWER = AIMessage("CLM-1003 is waiting in the queue.")
CLAIM_1003 = call("get_claim", claim_id="CLM-1003")
FIND_MAYA = AIMessage(
    "", tool_calls=[{"name": "find_customers", "args": {"name": "maya"}, "id": "find"}]
)


class Crash(BaseException):
    """The Copilot's process stopping partway through a step."""


def test_a_question_is_answered_with_a_card_for_its_lookup(client):
    llm = stub(
        costing(call("get_claim", claim_id="CLM-1003"), 1000, 40),
        costing(ANSWER, 2000, 40),
    )
    signed = ask(client, "What is CLM-1003?", llm)
    turn = last_turn(client, signed.conversation_id)
    assert turn["status"] == "done"
    assert turn["answer"] == ANSWER.text
    assert turn["model_calls"] == 2
    assert turn["cost"] == pytest.approx(0.0011)
    [step] = turn["steps"]
    shown = (step["kind"], step["name"], step["main_input"], step["state"])
    assert shown == ("claims", "get_claim", "CLM-1003", "done")
    assert step["inputs"] == {"claim_id": "CLM-1003"}
    assert '"claim_id": "CLM-1003"' in step["output"]
    assert step["seconds"] is not None


def look_up(client: TestClient, name: str) -> tuple[dict[str, Any], ToolMessage]:
    """Have the Copilot look up a term, and return its card and what the model got."""
    llm = stub(call(name, term="Carrier"), AIMessage("A carrier is..."))
    signed = ask(client, "What's a carrier?", llm)
    [step] = last_turn(client, signed.conversation_id)["steps"]
    got = llm.received[-1][-1]
    assert isinstance(got, ToolMessage)
    return step, got


def test_a_context_layer_lookup_is_the_same_on_both_routes(client, monkeypatch):
    straight, straight_answer = look_up(client, "lookup_term")
    gateway = Gateway(client)
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    monkeypatch.setattr(mcp_client, "client", gateway.client)
    through, through_answer = look_up(client, f"{CONTEXT}___lookup_term")
    assert gateway.calls == [(f"{CONTEXT}___lookup_term", {"term": "Carrier"})]
    assert straight_answer.text == through_answer.text
    for step in [straight, through]:
        assert (step["kind"], step["name"], step["main_input"]) == (
            "context",
            "lookup_term",
            "Carrier",
        )
        [source] = step["sources"]
        assert source["file"] == "glossary.yaml"
        assert source["owner"]


def test_on_the_gateway_the_copilot_has_only_the_context_layers_tools(
    client, monkeypatch
):
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    monkeypatch.setattr(mcp_client, "client", Gateway(client).client)
    llm = stub(ANSWER)
    ask(client, "Hello", llm)
    names = llm.bound[-1]["tools"]
    assert [name for name in names if name.startswith("undercover-app")] == []
    assert len([name for name in names if name.startswith(f"{CONTEXT}___")]) == 7
    assert llm.bound[-1]["parallel_tool_calls"] is False


def test_every_request_the_copilot_sends_to_the_gateway_is_the_handlers(
    client, monkeypatch
):
    gateway = Gateway(client)
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    monkeypatch.setattr(mcp_client, "client", gateway.client)
    look_up(client, f"{CONTEXT}___lookup_term")
    assert gateway.listed >= 1
    assert gateway.calls
    sent = {headers["authorization"] for headers in gateway.headers}
    assert sent == {f"Bearer {DANA}"}


def test_every_request_carries_the_handlers_sign_in_and_never_the_agents(
    client, monkeypatch
):
    conversation_id, turn_id = start(client, "What is CLM-1003?")
    seen = []

    def backend() -> TestClient:
        app_client = TestClient(app)
        app_client.event_hooks = {"request": [seen.append], "response": []}
        return app_client

    monkeypatch.setattr(api, "backend", backend)
    monkeypatch.setattr(copilot_api, "backend", backend)
    signed = turns.check(DANA, conversation_id, turn_id)
    llm = stub(call("get_claim", claim_id="CLM-1003"), ANSWER)
    turns.take_turn(signed, "What is CLM-1003?", llm)
    assert api.request("GET", "/api/health").is_success  # The agent's own client.
    copilots = seen[:-1]
    assert len(copilots) >= 5
    assert {r.headers["authorization"] for r in copilots} == {f"Bearer {DANA}"}
    assert seen[-1].headers["authorization"] == f"Bearer {tokens.AGENTS_TOKEN}"


def test_the_sign_in_is_never_saved(client, caplog, saver):
    caplog.set_level(logging.DEBUG)
    llm = stub(call("get_claim", claim_id="CLM-1003"), ANSWER)
    signed = ask(client, "What is CLM-1003?", llm)
    saved = leaves([saver.storage, saver.writes, saver.blobs])
    assert saved
    assert [leaf for leaf in saved if isinstance(leaf, str) and DANA in leaf] == []
    assert [b for b in saved if isinstance(b, bytes) and DANA.encode() in b] == []
    copilot = graph.build(DANA, stub())
    history = list(copilot.get_state_history(graph.settings(signed.conversation_id)))
    assert history
    assert [state for state in history if DANA in repr(state)] == []
    assert DANA not in repr(signed)
    turn = last_turn(client, signed.conversation_id)
    assert DANA not in json.dumps(turn)
    assert DANA not in caplog.text


def test_a_refusal_from_the_app_is_a_refused_card_and_the_model_hears_it(client):
    llm = stub(call("get_claim", claim_id="CLM-9999"), AIMessage("There's no such."))
    signed = ask(client, "What is CLM-9999?", llm)
    [step] = last_turn(client, signed.conversation_id)["steps"]
    assert (step["state"], step["reason"]) == ("refused", "Claim CLM-9999 not found")
    got = llm.received[-1][-1]
    assert isinstance(got, ToolMessage)
    assert got.status == "error"
    assert got.text == "Error: Claim CLM-9999 not found"


def test_a_tool_that_fails_is_a_failed_card(client, monkeypatch):
    def broken(*_):
        raise RuntimeError("The disk is full")

    monkeypatch.setattr(copilot_api, "list_claims", broken)
    llm = stub(call("list_claims"), AIMessage("I couldn't list them."))
    signed = ask(client, "List the claims", llm)
    [step] = last_turn(client, signed.conversation_id)["steps"]
    assert (step["state"], step["reason"]) == (
        "failed",
        "RuntimeError: The disk is full",
    )


def test_a_model_that_never_answers_fails_the_turn_and_the_handler_carries_on(
    client,
):
    conversation_id, turn_id = start(client, "List the claims")
    signed = turns.check(DANA, conversation_id, turn_id)
    with pytest.raises(graph.TooManyCalls):
        turns.take_turn(signed, "List the claims", endless(call("list_claims")))
    turn = last_turn(client, conversation_id)
    assert turn["status"] == "failed"
    assert turn["error"] == "The Copilot made 25 model calls without an answer"
    assert len(turn["steps"]) == 25
    ask(client, "Just say hello", stub(AIMessage("Hello.")), DANA, conversation_id)
    turn = last_turn(client, conversation_id)
    assert (turn["status"], turn["answer"], turn["model_calls"]) == (
        "done",
        "Hello.",
        1,
    )


def test_a_turn_stopped_partway_through_a_step_is_answered_first(client, monkeypatch):
    conversation_id, turn_id = start(client, "What is CLM-1003?")
    signed = turns.check(DANA, conversation_id, turn_id)

    def crash(*_):
        raise Crash

    with monkeypatch.context() as patched:
        patched.setattr(copilot_api, "get_claim", crash)
        with pytest.raises(Crash):
            turns.take_turn(signed, "What is CLM-1003?", stub(CLAIM_1003))
    started_at = (datetime.now(UTC) - timedelta(minutes=21)).isoformat()
    turn = store.found("turns", "Turn", turn_id=turn_id)
    store.put("turns", {**turn, "started_at": started_at})
    assert last_turn(client, conversation_id)["status"] == "stopped"
    llm = stub(AIMessage("Sorry, that stopped. CLM-1003 is waiting."))
    ask(client, "Try again", llm, DANA, conversation_id)
    *_, stopped, asked = llm.received[-1]
    assert isinstance(stopped, ToolMessage)
    assert stopped.text == turns.STOPPED_STEP
    assert isinstance(asked, HumanMessage)
    assert asked.text == "Try again"
    assert last_turn(client, conversation_id)["status"] == "done"


def test_a_sign_in_the_app_refuses_ends_the_turn_before_any_model_call(client):
    conversation_id, turn_id = start(client, "What is CLM-1003?")
    wrong = tokens.token(tokens.EMAILS["HND-01"], key=tokens.OTHER_KEY)
    with pytest.raises(harness.Refused) as refused:
        turns.check(wrong, conversation_id, turn_id)
    assert refused.value.by == "the app"


def test_another_handlers_conversation_is_refused(client):
    conversation_id, turn_id = start(client, "What is CLM-1003?")
    with pytest.raises(harness.Refused) as refused:
        turns.check(MARCUS, conversation_id, turn_id)
    assert refused.value.reason == f"Conversation {conversation_id} not found"


def test_a_turn_that_isnt_working_is_refused(client):
    signed = ask(client, "Hello", stub(AIMessage("Hello.")))
    with pytest.raises(harness.Refused) as refused:
        turns.check(DANA, signed.conversation_id, signed.turn_id)
    assert refused.value.reason == f"Turn {signed.turn_id} isn't working: it's done."


def test_a_turn_with_no_answer_fails(client):
    conversation_id, turn_id = start(client, "Hello")
    signed = turns.check(DANA, conversation_id, turn_id)
    with pytest.raises(turns.NoAnswer):
        turns.take_turn(signed, "Hello", stub(AIMessage("")))
    turn = last_turn(client, conversation_id)
    assert turn["error"] == "The Copilot finished without an answer"


def test_the_handler_is_named_in_the_prompt(client):
    llm = stub(ANSWER)
    ask(client, "Who am I?", llm, MARCUS)
    system = llm.received[-1][0].text
    assert "You work for Marcus Oyelaran (HND-02)" in system
    assert "They can't sign off payouts over the approval limit" in system


def test_the_model_is_told_to_choose_a_held_payout_and_look_claims_up_again(client):
    llm = stub(ANSWER)
    ask(client, "Sign off on another one.", llm)
    system = llm.received[-1][0].text
    assert "without naming a claim" in system
    assert "choose one yourself" in system
    assert "look it up again rather than going by what an earlier turn found" in system


def test_a_conversation_carries_on_from_its_saved_state(client):
    signed = ask(client, "What is CLM-1003?", stub(ANSWER))
    llm = stub(AIMessage("It's for Maya."))
    ask(client, "Whose is it?", llm, DANA, signed.conversation_id)
    texts = [message.text for message in llm.received[-1][1:]]
    assert texts == ["What is CLM-1003?", ANSWER.text, "Whose is it?"]


def test_finding_customers_and_what_needs_a_handler(client):
    llm = stub(
        FIND_MAYA,
        call("needs_a_handler"),
        AIMessage("Done."),
    )
    signed = ask(client, "Find Maya", llm)
    found, needed = last_turn(client, signed.conversation_id)["steps"]
    assert (found["kind"], found["main_input"]) == ("customers", "maya")
    assert "Maya Patel" in found["output"]
    assert needed["kind"] == "claims"
    assert json.loads(needed["output"]) == {
        "held_for_sign_off": [],
        "referred": [],
        "left_for_a_handler": [],
        "sent_back_not_yet_worked": [],
    }


def test_the_model_is_told_each_tool_without_its_sign_in():
    for each in [*tools.lookups(), *tools.actions()]:
        told = convert_to_openai_tool(each)["function"]["parameters"]
        assert "runtime" not in told.get("properties", {}), each.name
