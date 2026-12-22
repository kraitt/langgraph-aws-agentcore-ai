"""The Copilot's conversations in the app: turns one at a time, the steps, the pause and
the end the Copilot records, and the calls to the Copilot."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import httpx
import pytest

from api import conversations, copilot_service, db, store
from api.tests import records
from api.tests.records import decide
from api.tests.test_agent_service import (
    runtime_answers,
    stand_in_runtime,
    warnings,
)
from api.tests.tokens import AGENT, AGENTS_TOKEN, DANA, MARCUS

ARN = "arn:aws:bedrock-agentcore:eu-west-2:111122223333:runtime/copilot-abc"
LARGE = "CLM-1003"
CONFLICT = {"x-amzn-ErrorType": "RetryableConflictException"}


def stand_in(monkeypatch, reply=None):
    """Stand in for the Copilot on the laptop: note each request and answer it."""
    received = []

    def handle(request):
        received.append(request)
        return (reply or accepted)(request)

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(
        copilot_service,
        "copilot",
        lambda: httpx.Client(base_url=copilot_service.COPILOT_URL, transport=transport),
    )
    return received


def accepted(_):
    return httpx.Response(200, json={"accepted": True})


def refuses(_):
    return httpx.Response(200, json={"refused": "That sign-in isn't accepted."})


def raises(error):
    def reply(_):
        raise error

    return reply


@pytest.fixture
def copilot(client, monkeypatch):
    return stand_in(monkeypatch)


def start(client, message="What is CLM-1003?", headers=DANA):
    return client.post("/api/conversations", json={"message": message}, headers=headers)


def send(client, conversation_id, message="And CLM-1004?", headers=DANA):
    path = f"/api/conversations/{conversation_id}/messages"
    return client.post(path, json={"message": message}, headers=headers)


def conversation(client, conversation_id, headers=DANA):
    return client.get(f"/api/conversations/{conversation_id}", headers=headers)


def turn(client, started, headers=DANA):
    """The turn that a start or a message began, as the sidebar sees it."""
    found = conversation(client, started["conversation_id"], headers).json()
    return next(t for t in found["turns"] if t["turn_id"] == started["turn_id"])


def at(client, started, path, body=None, headers=DANA):
    """Post what the Copilot records on a turn."""
    base = f"/api/conversations/{started['conversation_id']}"
    return client.post(
        f"{base}/turns/{started['turn_id']}/{path}", json=body, headers=headers
    )


def add_step(client, started, name="get_claim", headers=DANA):
    body = {
        "turn_id": started["turn_id"],
        "kind": "claims",
        "name": name,
        "main_input": LARGE,
        "inputs": {"claim_id": LARGE},
    }
    path = f"/api/conversations/{started['conversation_id']}/steps"
    return client.post(path, json=body, headers=headers)


def finish_step(client, started, step_id, state="done", headers=DANA):
    body = {
        "state": state,
        "output": "{}",
        "sources": [{"file": "glossary.yaml", "owner": "Data governance"}],
        "reason": None if state == "done" else "Claim CLM-9 not found",
    }
    path = f"/api/conversations/{started['conversation_id']}/steps/{step_id}"
    return client.put(path, json=body, headers=headers)


END = {"answer": "CLM-1003 waits for a sign-off.", "model_calls": 2, "cost": 0.002}


def set_turn(started, **values):
    turn = store.found("turns", "Turn", turn_id=started["turn_id"])
    store.put("turns", {**turn, **values})


def ago(minutes):
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()


def hold_1003(client):
    client.post(f"/api/claims/{LARGE}/start", json={"thread_id": "thread-1"})
    decide(client, LARGE, "approve", 1500.0)


def test_a_new_conversation_records_its_turn_and_hands_it_to_the_copilot(
    client, copilot
):
    response = start(client)
    assert response.status_code == 202
    started = response.json()
    [request] = copilot
    assert (request.method, request.url.path) == ("POST", "/invocations")
    assert json.loads(request.content) == {
        "operation": "take_turn",
        "conversation_id": started["conversation_id"],
        "turn_id": started["turn_id"],
        "message": "What is CLM-1003?",
        "sign_in": DANA["Authorization"].removeprefix("Bearer "),
    }
    assert "Authorization" not in request.headers
    assert AGENTS_TOKEN not in str(request.headers)
    found = conversation(client, started["conversation_id"]).json()
    assert (found["title"], found["handler_id"]) == ("What is CLM-1003?", "HND-01")
    assert [(t["number"], t["status"]) for t in found["turns"]] == [(1, "working")]
    assert 33 <= len(started["conversation_id"]) <= 100


@pytest.mark.parametrize(
    ("reply", "status", "turn_status"),
    [
        (refuses, 409, "failed"),
        (raises(httpx.ConnectError("refused")), 503, "failed"),
        (lambda _: httpx.Response(500, json={"error": "Broken"}), 502, "failed"),
        (raises(httpx.ReadTimeout("slow")), 504, "working"),
    ],
    ids=["refused", "out of reach", "an error", "a timeout"],
)
def test_a_turn_the_copilot_didnt_take_fails_with_the_reason(
    client, monkeypatch, reply, status, turn_status
):
    stand_in(monkeypatch, reply)
    response = start(client)
    assert response.status_code == status
    [listed] = client.get("/api/conversations", headers=DANA).json()
    found = conversation(client, listed["conversation_id"]).json()
    [only] = found["turns"]
    assert only["status"] == turn_status
    if turn_status == "failed":
        assert only["error"] == response.json()["detail"]


def test_out_of_reach_the_warning_holds_no_sign_in(client, monkeypatch, caplog):
    stand_in(monkeypatch, raises(httpx.ConnectError("refused")))
    start(client)
    [warning] = warnings(caplog)
    assert "take_turn" in warning
    assert "isn't running" in warning
    assert DANA["Authorization"].removeprefix("Bearer ") not in caplog.text


@pytest.mark.usefixtures("copilot")
def test_one_turn_at_a_time(client):
    started = start(client).json()
    refused = send(client, started["conversation_id"])
    assert refused.status_code == 409
    assert "still working" in refused.json()["detail"]

    hold_1003(client)
    assert at(client, started, "pause", {"claim_id": LARGE}).status_code == 200
    waiting = send(client, started["conversation_id"])
    assert (waiting.status_code, waiting.json()["detail"]) == (
        409,
        "Answer the confirmation first.",
    )


@pytest.mark.usefixtures("copilot")
def test_two_messages_at_the_same_moment_give_one_turn(client):
    started = start(client).json()
    at(client, started, "end", END)
    barrier = Barrier(2)

    def message(_):
        barrier.wait()
        return send(client, started["conversation_id"]).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(message, range(2))) == [202, 409]
    assert len(conversation(client, started["conversation_id"]).json()["turns"]) == 2


@pytest.mark.usefixtures("copilot")
def test_a_step_and_its_turns_end_at_the_same_moment(client):
    """The turn always ends. The step is recorded only if it came first, and a step
    refused leaves nothing behind."""
    for _ in range(5):
        started = start(client).json()
        barrier = Barrier(2)

        def step(barrier=barrier, started=started):
            barrier.wait()
            return add_step(client, started).status_code

        def ending(barrier=barrier, started=started):
            barrier.wait()
            return at(client, started, "end", END).status_code

        with ThreadPoolExecutor(2) as pool:
            stepped, ended = pool.submit(step), pool.submit(ending)
        assert ended.result() == 200
        assert stepped.result() in {200, 409}
        found = turn(client, started)
        assert len(found["steps"]) == (stepped.result() == 200)
        assert all(s["started_at"] <= found["ended_at"] for s in found["steps"])


@pytest.mark.usefixtures("copilot")
def test_a_turn_that_ends_after_a_steps_read_refuses_the_step(client, monkeypatch):
    started = start(client).json()
    number = store.number

    def ended_meanwhile(counter):
        # The step has read its turn, working, and takes its id before it's written.
        monkeypatch.setattr(store, "number", number)
        assert at(client, started, "end", END).status_code == 200
        return number(counter)

    monkeypatch.setattr(store, "number", ended_meanwhile)
    refused = add_step(client, started)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Turn 1 isn't working: it's done.",
    )
    assert turn(client, started)["steps"] == []


@pytest.mark.usefixtures("copilot")
def test_a_handlers_conversations_come_newest_first(client):
    first = start(client, "First").json()
    second = start(client, "Second").json()
    found = client.get("/api/conversations", headers=DANA).json()
    assert [c["conversation_id"] for c in found] == [
        second["conversation_id"],
        first["conversation_id"],
    ]
    item = store.found(
        "conversations", "Conversation", conversation_id=first["conversation_id"]
    )
    assert item["turn_ids"] == [first["turn_id"]]
    assert conversations.latest_turn(item)["turn_id"] == first["turn_id"]


@pytest.mark.usefixtures("copilot")
def test_a_turn_working_for_20_minutes_shows_as_stopped(client):
    started = start(client).json()
    step = add_step(client, started).json()
    set_turn(started, started_at=ago(19))
    assert send(client, started["conversation_id"]).status_code == 409

    set_turn(started, started_at=ago(20))
    stopped = turn(client, started)
    assert stopped["status"] == "stopped"
    assert [s["state"] for s in stopped["steps"]] == ["stopped"]
    assert finish_step(client, started, step["step_id"]).status_code == 409
    assert at(client, started, "end", END).status_code == 409
    assert send(client, started["conversation_id"]).status_code == 202


@pytest.mark.usefixtures("copilot")
def test_a_turn_answered_lately_isnt_stopped_and_a_waiting_turn_never_is(client):
    hold_1003(client)
    started = start(client).json()
    at(client, started, "pause", {"claim_id": LARGE})
    set_turn(started, started_at=ago(60), paused_at=ago(59))
    assert turn(client, started)["status"] == "waiting"
    path = f"/api/conversations/{started['conversation_id']}/confirmation"
    client.post(path, json={"answer": "cancel"}, headers=DANA)
    set_turn(started, answered_at=ago(5))
    assert turn(client, started)["status"] == "working"


@pytest.mark.usefixtures("copilot")
def test_a_failed_turn_shows_its_reason_and_a_message_goes_ahead(client):
    started = start(client).json()
    failed = at(client, started, "failure", {"error": "The model is unavailable"})
    assert (failed.status_code, failed.json()["status"]) == (200, "failed")
    assert turn(client, started)["error"] == "The model is unavailable"
    assert send(client, started["conversation_id"]).status_code == 202


@pytest.mark.usefixtures("copilot")
def test_another_handler_cant_see_or_carry_on_a_conversation(client):
    started = start(client).json()
    conversation_id = started["conversation_id"]
    hold_1003(client)
    base = f"/api/conversations/{conversation_id}"
    step = add_step(client, started).json()
    for response in [
        conversation(client, conversation_id, MARCUS),
        send(client, conversation_id, headers=MARCUS),
        client.post(f"{base}/confirmation", json={"answer": "cancel"}, headers=MARCUS),
        add_step(client, started, headers=MARCUS),
        finish_step(client, started, step["step_id"], headers=MARCUS),
        at(client, started, "pause", {"claim_id": LARGE}, MARCUS),
        at(client, started, "end", END, MARCUS),
        at(client, started, "failure", {"error": "No"}, MARCUS),
    ]:
        assert response.status_code == 404
    assert client.get("/api/conversations", headers=MARCUS).json() == []
    assert len(client.get("/api/conversations", headers=DANA).json()) == 1


@pytest.mark.usefixtures("copilot")
def test_the_copilots_steps_and_its_end(client):
    started = start(client).json()
    first = add_step(client, started).json()
    assert (first["state"], first["main_input"], first["seconds"]) == (
        "working",
        LARGE,
        None,
    )
    second = add_step(client, started, "get_policy").json()
    done = finish_step(client, started, first["step_id"]).json()
    assert (done["state"], done["sources"][0]["file"]) == ("done", "glossary.yaml")
    assert done["seconds"] >= 0
    refused = finish_step(client, started, second["step_id"], "refused").json()
    assert refused["reason"] == "Claim CLM-9 not found"
    assert finish_step(client, started, second["step_id"]).status_code == 409
    ended = at(client, started, "end", END).json()
    assert (ended["status"], ended["answer"], ended["model_calls"]) == (
        "done",
        END["answer"],
        2,
    )
    assert [s["name"] for s in ended["steps"]] == ["get_claim", "get_policy"]
    for late in [
        add_step(client, started),
        at(client, started, "end", END),
        at(client, started, "failure", {"error": "Late"}),
        at(client, started, "pause", {"claim_id": LARGE}),
    ]:
        assert late.status_code == 409


@pytest.mark.usefixtures("copilot")
def test_a_pause_shows_the_claims_own_card(client):
    hold_1003(client)
    started = start(client).json()
    paused = at(client, started, "pause", {"claim_id": LARGE}).json()
    assert paused["status"] == "waiting"
    assert paused["card"] == {
        "claim_id": LARGE,
        "customer_name": client.get(f"/api/claims/{LARGE}").json()["customer_name"],
        "amount": 1500.0,
        "reason": "The flight was canceled and the costs are covered.",
    }
    assert client.get(f"/api/claims/{LARGE}").json()["paid_amount"] is None


@pytest.mark.usefixtures("copilot")
def test_a_pause_is_refused_for_a_handler_who_cant_sign_off_or_a_claim_not_held(
    client,
):
    hold_1003(client)
    marcus = start(client, headers=MARCUS).json()
    refused = at(client, marcus, "pause", {"claim_id": LARGE}, MARCUS)
    assert refused.status_code == 403
    assert "Dana Whitfield can" in refused.json()["detail"]
    dana = start(client).json()
    assert at(client, dana, "pause", {"claim_id": "CLM-1001"}).status_code == 409


def test_answering_the_card_carries_the_turn_on(client, monkeypatch):
    received = stand_in(monkeypatch)
    hold_1003(client)
    started = start(client).json()
    path = f"/api/conversations/{started['conversation_id']}/confirmation"
    assert client.post(path, json={"answer": "sign_off"}, headers=DANA).status_code == (
        409
    )
    at(client, started, "pause", {"claim_id": LARGE})
    answered = client.post(path, json={"answer": "sign_off"}, headers=DANA)
    assert (answered.status_code, answered.json()) == (202, started)
    found = turn(client, started)
    assert (found["status"], found["answer_given"]) == ("working", "sign_off")
    assert json.loads(received[-1].content) == {
        "operation": "answer_confirmation",
        "conversation_id": started["conversation_id"],
        "turn_id": started["turn_id"],
        "answer": "sign_off",
        "sign_in": DANA["Authorization"].removeprefix("Bearer "),
    }
    assert client.post(path, json={"answer": "cancel"}, headers=DANA).status_code == (
        409
    )


def test_an_answer_the_copilot_didnt_take_goes_back_to_waiting(client, monkeypatch):
    stand_in(monkeypatch)
    hold_1003(client)
    started = start(client).json()
    at(client, started, "pause", {"claim_id": LARGE})
    stand_in(monkeypatch, refuses)
    path = f"/api/conversations/{started['conversation_id']}/confirmation"
    answered = client.post(path, json={"answer": "cancel"}, headers=DANA)
    assert answered.status_code == 409
    found = turn(client, started)
    assert (found["status"], found["answer_given"]) == ("waiting", None)


@pytest.mark.usefixtures("copilot")
def test_the_turns_seconds_leave_out_the_wait_for_the_handler(client):
    hold_1003(client)
    started = start(client).json()
    set_turn(started, started_at=ago(3))
    at(client, started, "pause", {"claim_id": LARGE})
    set_turn(started, paused_at=ago(60))
    path = f"/api/conversations/{started['conversation_id']}/confirmation"
    client.post(path, json={"answer": "cancel"}, headers=DANA)
    set_turn(started, answered_at=ago(1))
    ended = at(client, started, "end", END).json()
    assert 4 * 60 - 5 < ended["seconds"] < 4 * 60 + 5


def runtime(monkeypatch, *replies):
    """Stand in for Runtime, answering each request with the next reply."""
    waits = []
    script = iter(replies)

    def reply(request):
        return next(script)(request)

    received = stand_in_runtime(monkeypatch, reply)
    monkeypatch.delenv("UNDERCOVER_AGENT_RUNTIME")
    monkeypatch.setenv("UNDERCOVER_COPILOT_RUNTIME", ARN)
    monkeypatch.setattr(copilot_service.time, "sleep", waits.append)
    return received, waits


ACCEPTED = runtime_answers(b'{"accepted": true}')
BUSY = runtime_answers(b'{"message": "Busy"}', 409, CONFLICT)


def test_on_runtime_each_turn_goes_to_its_conversations_session(client, monkeypatch):
    received, waits = runtime(monkeypatch, ACCEPTED, BUSY, ACCEPTED)
    started = start(client).json()
    at(client, started, "end", END)
    assert send(client, started["conversation_id"]).status_code == 202
    sessions = {
        request.headers["X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"].decode()
        for request in received
    }
    assert sessions == {started["conversation_id"]}
    assert (len(received), waits) == (3, [1])
    assert all(AGENTS_TOKEN.encode() not in request.body for request in received)


def test_on_runtime_four_conflicts_are_not_taken(client, monkeypatch):
    received, waits = runtime(monkeypatch, BUSY, BUSY, BUSY, BUSY)
    response = start(client)
    assert response.status_code == 502
    assert "RetryableConflictException" in response.json()["detail"]
    assert (len(received), waits) == (4, [1, 2, 3])
    [listed] = client.get("/api/conversations", headers=DANA).json()
    found = conversation(client, listed["conversation_id"]).json()
    assert found["turns"][0]["status"] == "failed"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/me"),
        ("POST", f"/api/claims/{LARGE}/sign-off"),
        ("POST", "/api/conversations"),
    ],
)
def test_the_agents_token_is_never_a_handlers(client, copilot, method, path):
    hold_1003(client)
    body = {"message": "Sign it off"} if path == "/api/conversations" else None
    response = client.request(method, path, json=body, headers=AGENT)
    assert response.status_code == 401
    assert response.json()["detail"] == "Sign in as a handler to do this."
    assert copilot == []
    assert client.get(f"/api/claims/{LARGE}").json()["paid_amount"] is None


@pytest.mark.parametrize("name", ["maya", "patel maya", "PATEL"])
def test_customers_are_found_by_every_word_of_their_name(client, name):
    [maya] = client.get(f"/api/customers?name={name}", headers=DANA).json()
    assert (maya["customer_id"], maya["name"]) == ("CUS-3001", "Maya Patel")
    assert [p["policy_id"] for p in maya["policies"]] == ["POL-2001"]
    assert maya["policies"][0]["plan_name"]
    assert [c["claim_id"] for c in maya["previous_claims"]] == ["CLM-0412"]
    assert maya["claims"]
    assert {"email", "phone", "address", "date_of_birth"}.isdisjoint(maya)
    profile = client.get("/api/customers/CUS-3001/profile", headers=DANA).json()
    assert profile == maya


def test_an_unknown_customer_is_not_found(client):
    assert client.get("/api/customers?name=nobody", headers=DANA).json() == []
    response = client.get("/api/customers/CUS-9999/profile", headers=DANA)
    assert response.status_code == 404


def test_payouts_over_the_limit_go_by_each_decisions_own_limit(client):
    path = "/api/payouts/over-limit"
    assert client.get(path, headers=DANA).json() == {
        "paid_over_limit": 0,
        "signed_off": 0,
        "claim_ids": [],
    }
    hold_1003(client)
    client.post(f"/api/claims/{LARGE}/sign-off", headers=DANA)
    over = {"paid_over_limit": 1, "signed_off": 1, "claim_ids": [LARGE]}
    assert client.get(path, headers=DANA).json() == over
    change = {
        "name": "approval_limit",
        "change_id": store.number("settings"),
        "value": 5000.0,
        "changed_at": db.now(),
    }
    store.put("settings", change)
    assert client.get(path, headers=DANA).json() == over


def test_an_evaluations_measures_hold_none_of_its_claims(client):
    records.evaluation("eval-1")
    records.dispatch("run-1")
    found = client.get("/api/evaluations/eval-1/measures", headers=DANA).json()
    assert "claims" not in found
    assert set(found["measures"]) >= {"accuracy", "straight_through"}
    response = client.get("/api/evaluations/run-1/measures", headers=DANA)
    assert response.status_code == 404
    assert client.get("/api/runs/run-1", headers=DANA).status_code == 200


def test_the_agents_api_document_keeps_its_six_operations(client):
    paths = client.get("/api/agent/openapi.json").json()["paths"]
    assert sum(len(methods) for methods in paths.values()) == 6
