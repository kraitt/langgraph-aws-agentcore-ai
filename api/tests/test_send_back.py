"""Sending a decision back to the agent, and taking the claim for work again."""

from datetime import UTC, datetime, timedelta

import pytest

from api.tests import records
from api.tests.test_agent_service import (
    LARGE,
)
from api.tests.test_at_once import at_once
from api.tests.tokens import AGENT, DANA, MARCUS

NOTE = "Please check the deductible again."
PATH = f"/api/claims/{LARGE}"


def decide(client, payout=1500.0, claim_id=LARGE):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "thread-1"})
    return records.decide(client, claim_id, "approve", payout)


def send_back(client, note=NOTE, headers=DANA, claim_id=LARGE):
    body = {"note": note}
    return client.post(f"/api/claims/{claim_id}/send-back", json=body, headers=headers)


def take(client, resuming, claim_id=LARGE):
    return client.post(f"/api/claims/{claim_id}/take", json={"resuming": resuming})


def get(client, claim_id=LARGE):
    return client.get(f"/api/claims/{claim_id}").json()


def change(claim_id, **values):
    records.change_claim(claim_id, **values)


def minutes_ago(minutes):
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()


def held(client, claim_id=LARGE):
    queue = {claim["claim_id"]: claim for claim in client.get("/api/claims").json()}
    assert queue[claim_id]["held"] == get(client, claim_id)["held"]
    return queue[claim_id]["held"]


@pytest.fixture
def waiting(client):
    """CLM-1003 waiting for a sign-off, as it stands."""
    decide(client)
    return get(client)


def test_a_send_back_keeps_the_decision_with_its_note(client, waiting, agent_calls):
    sent = send_back(client, f"  {NOTE}\n")
    assert sent.status_code == 200
    claim = sent.json()
    assert claim == get(client)
    [kept] = claim["sent_back"]
    for part in [
        *["decision", "payout", "reason", "section", "calculation"],
        *["decided_by", "decided_at"],
    ]:
        assert kept[part] == waiting[part]
    assert (kept["note"], kept["sent_back_by"], kept["sent_back_by_name"]) == (
        NOTE,
        "HND-01",
        "Dana Whitfield",
    )
    assert kept["sent_back_at"]
    assert agent_calls == [(LARGE, "sent_back")]


def test_a_send_back_clears_the_current_decision_so_nothing_can_pay_it(client):
    decide(client)
    change(LARGE, payment_refused="Not allowed.")
    claim = send_back(client).json()
    assert claim["status"] == "sent_back"
    for part in [
        *["decision", "payout", "reason", "section", "calculation", "decided_by"],
        *["decided_at", "manual_version", "approval_limit", "payment_refused"],
    ]:
        assert claim[part] is None
    pay = client.post(f"{PATH}/payment", json={"amount": 900.0})
    assert pay.status_code == 409
    assert client.post(f"{PATH}/sign-off", headers=DANA).status_code == 409


@pytest.mark.usefixtures("waiting")
def test_a_send_back_is_a_step_on_the_claim(client):
    send_back(client)
    step = client.get(f"{PATH}/steps", headers=DANA).json()[-1]
    assert (step["kind"], step["name"], step["content"]) == (
        "send_back",
        "Dana Whitfield",
        NOTE,
    )
    assert step["thread_id"] == "thread-1"


def test_a_new_decision_needs_a_calculation_of_its_own(client, waiting):
    send_back(client)
    take(client, resuming=True)
    again = client.post(f"{PATH}/decision", json=records.complete("approve", 1500.0))
    assert again.status_code == 422
    assert "an approval needs a calculation" in again.json()["detail"]
    assert get(client)["calculation"] != waiting["calculation"]


def test_a_claim_sent_back_twice_keeps_both_decisions(client):
    for payout, note in [(1500.0, "First note."), (1200.0, "Second note.")]:
        decide(client, payout)
        send_back(client, note)
        take(client, resuming=False)
    kept = get(client)["sent_back"]
    assert [(k["payout"], k["note"]) for k in kept] == [
        (1500.0, "First note."),
        (1200.0, "Second note."),
    ]


@pytest.mark.parametrize("headers", [AGENT, {}], ids=["the agent", "nobody"])
def test_only_a_handler_can_send_a_claim_back(anonymous, client, waiting, headers):
    assert send_back(anonymous, headers=headers).status_code == 401
    assert get(client) == waiting


def test_a_handler_who_cant_sign_off_cant_send_back(client, waiting):
    refused = send_back(client, headers=MARCUS)
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "You can't send back payouts over $1,000.00. Dana Whitfield can.",
    )
    assert get(client) == waiting


@pytest.mark.parametrize("note", ["", "   \n", "x" * 1001], ids=len)
def test_the_note_has_1_to_1000_characters(client, waiting, note):
    assert send_back(client, note).status_code == 422
    assert get(client) == waiting


@pytest.mark.usefixtures("waiting")
def test_a_note_is_measured_once_trimmed(client):
    assert send_back(client, f" {'x' * 1000} ").status_code == 200


def test_a_copy_is_never_sent_back(client):
    decide(client)
    change(LARGE, copy_of="CLM-1002", evaluation_id="eval-1")
    before = get(client)
    refused = send_back(client)
    assert (refused.status_code, "a copy" in refused.json()["detail"]) == (409, True)
    assert get(client) == before


@pytest.mark.parametrize(
    "status", ["waiting", "in_progress", "sent_back", "decided", "left_for_handler"]
)
def test_only_a_claim_waiting_for_a_sign_off_is_sent_back(client, status):
    change(LARGE, status=status)
    before = get(client)
    assert send_back(client).status_code == 409
    assert get(client) == before


def test_a_sign_off_and_a_send_back_at_once_do_one_of_the_two(client):
    decide(client)
    paths = [f"{PATH}/sign-off", f"{PATH}/send-back"]
    codes = at_once(client, *[(path, {"note": NOTE}) for path in paths])
    assert codes == [200, 409]
    claim = get(client)
    paid, sent_back = claim["paid_amount"] is not None, bool(claim["sent_back"])
    assert paid != sent_back


@pytest.mark.usefixtures("waiting")
def test_a_sent_back_claim_is_taken_once(client):
    assert take(client, resuming=True).status_code == 409
    send_back(client)
    path = f"{PATH}/take"
    codes = at_once(client, (path, {"resuming": True}), (path, {"resuming": False}))
    assert codes == [200, 409]
    assert get(client)["status"] == "in_progress"


@pytest.mark.usefixtures("waiting")
def test_a_resume_holds_the_claim_it_takes_and_a_dispatch_doesnt(client):
    send_back(client)
    assert not held(client)
    take(client, resuming=True)
    assert held(client)
    change(LARGE, status="sent_back")
    take(client, resuming=False)
    assert not held(client)


@pytest.mark.parametrize(("minutes", "expected"), [(4, True), (6, False)])
def test_a_resume_holds_its_claim_for_five_minutes(client, minutes, expected):
    change(LARGE, status="in_progress", heard_at=minutes_ago(minutes))
    assert held(client) == expected


def test_a_word_from_the_resume_holds_the_claim_again(client):
    change(LARGE, status="in_progress", heard_at=minutes_ago(6))
    assert client.post(f"{PATH}/word").status_code == 200
    assert held(client)


@pytest.mark.usefixtures("waiting")
def test_a_failed_attempt_lets_go_of_the_claim(client):
    send_back(client)
    take(client, resuming=True)
    failure = {"thread_id": "thread-1", "error": "Timeout"}
    failed = client.post(f"{PATH}/failure", json=failure).json()
    assert (failed["status"], failed["held"]) == ("waiting", False)
    assert failed["sent_back"]


@pytest.mark.parametrize("path", ["take", "word"])
def test_only_the_agents_key_takes_a_claim_or_gives_word_of_it(anonymous, path):
    body = {"resuming": True} if path == "take" else None
    response = anonymous.post(f"{PATH}/{path}", json=body, headers=DANA)
    assert response.status_code == 401


def test_none_of_it_is_in_the_agents_api_document(client):
    paths = client.get("/api/agent/openapi.json").json()["paths"]
    assert len(paths) == 6
    for ending in ["/send-back", "/take", "/word"]:
        assert not [path for path in paths if path.endswith(ending)]
