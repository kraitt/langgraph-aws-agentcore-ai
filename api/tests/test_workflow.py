import json
import math

import pytest

from api.tests import records
from api.tests.records import complete
from api.tests.test_at_once import headers
from api.tests.tokens import DANA, MARCUS, bearer, token

LARGE = "CLM-1003"  # $3,800 claimed, for payouts over the $1,000 limit


def start(client, claim_id="CLM-1001", thread_id="thread-1"):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})


def decide(client, decision, payout, claim_id="CLM-1001"):
    return records.decide(client, claim_id, decision, payout)


def pay(client, amount, claim_id="CLM-1001"):
    return client.post(f"/api/claims/{claim_id}/payment", json={"amount": amount})


def sign_off(client, headers=DANA, claim_id="CLM-1001"):
    return client.post(f"/api/claims/{claim_id}/sign-off", headers=headers)


def add_step(client, thread_id, name, claim_id="CLM-1001"):
    return client.post(
        f"/api/claims/{claim_id}/steps",
        json={"thread_id": thread_id, "kind": "message", "name": name, "content": ""},
    )


def test_start_moves_a_waiting_claim_to_in_progress(client):
    claim = start(client).json()
    assert claim["status"] == "in_progress"
    assert claim["thread_id"] == "thread-1"


def test_start_retries_a_claim_in_progress(client):
    start(client)
    assert start(client, thread_id="thread-2").json()["thread_id"] == "thread-2"


def test_start_refuses_a_decided_claim(client):
    start(client)
    decide(client, "decline", 0)
    assert start(client).status_code == 409


@pytest.mark.parametrize(
    ("decision", "payout", "status"),
    [
        ("approve", 420.0, "decided"),
        ("approve", 1000.0, "decided"),
        ("approve", 1500.0, "awaiting_sign_off"),
        ("decline", 0, "decided"),
        ("refer", 0, "decided"),
    ],
)
def test_decide(client, decision, payout, status):
    start(client, LARGE)
    claim = decide(client, decision, payout, LARGE).json()
    assert claim["status"] == status
    assert claim["decision"] == decision
    assert claim["payout"] == payout
    assert claim["section"] == "Section 3, Trip Delay"
    assert claim["decided_at"]


def test_a_decision_records_the_claims_manual_version(client):
    start(client)
    assert decide(client, "decline", 0).json()["manual_version"] == "2026.2"


def test_decide_rounds_the_payout_to_cents(client):
    start(client)
    assert decide(client, "approve", 420.004).json()["payout"] == 420.0


@pytest.mark.parametrize(
    ("decision", "payout"),
    [("decline", 50.0), ("refer", 10.0), ("approve", 0), ("approve", -5.0)],
)
def test_decide_checks_the_payout(client, decision, payout):
    start(client)
    response = decide(client, decision, payout)
    assert response.status_code == 422
    assert client.get("/api/claims/CLM-1001").json()["status"] == "in_progress"


@pytest.mark.parametrize("payout", [math.nan, math.inf])
def test_decide_refuses_a_payout_that_is_not_a_number(client, payout):
    start(client)
    body = complete("approve", payout)
    response = client.post(
        "/api/claims/CLM-1001/decision",
        content=json.dumps(body),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert client.get("/api/claims/CLM-1001").json()["status"] == "in_progress"


def test_an_approval_pays_no_more_than_the_amount_claimed(client):
    start(client)
    response = decide(client, "approve", 420.01)
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "An approval can't pay more than the amount claimed, $420.00"
    )
    assert client.get("/api/claims/CLM-1001").json()["status"] == "in_progress"


def test_decide_needs_a_claim_in_progress(client):
    assert decide(client, "approve", 420.0).status_code == 409
    start(client)
    decide(client, "approve", 420.0)
    assert decide(client, "decline", 0).status_code == 409


def test_pay_an_approved_claim(client):
    start(client)
    decide(client, "approve", 420.0)
    claim = pay(client, 420.0).json()
    assert claim["paid_amount"] == 420.0
    assert claim["paid_at"]


def test_a_repeated_payment_counts_as_done(client):
    start(client)
    decide(client, "approve", 420.0)
    paid = pay(client, 420.0).json()
    again = pay(client, 420.0)
    assert again.status_code == 200
    assert again.json()["paid_at"] == paid["paid_at"]
    assert pay(client, 400.0).status_code == 409


def test_a_repeated_decision_counts_as_done(client):
    start(client)
    decided = decide(client, "approve", 420.0).json()
    again = decide(client, "approve", 420.0)
    assert again.status_code == 200
    assert again.json()["decided_at"] == decided["decided_at"]
    assert decide(client, "approve", 400.0).status_code == 409
    assert decide(client, "decline", 0).status_code == 409


def test_pay_the_approved_amount_only(client):
    start(client)
    decide(client, "approve", 420.0)
    assert pay(client, 400.0).status_code == 422
    assert client.get("/api/claims/CLM-1001").json()["paid_amount"] is None


def test_pay_refuses_a_claim_that_is_not_approved(client):
    start(client)
    decide(client, "decline", 0)
    assert pay(client, 0.01).status_code == 409


def test_pay_over_the_limit_needs_a_sign_off(client):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    response = pay(client, 1500.0, LARGE)
    assert response.status_code == 403
    assert "needs a handler's sign-off" in response.json()["detail"]
    claim = client.get(f"/api/claims/{LARGE}").json()
    assert claim["status"] == "awaiting_sign_off"
    assert claim["paid_amount"] is None


def test_pay_at_the_limit_needs_no_sign_off(client):
    start(client, LARGE)
    decide(client, "approve", 1000.0, LARGE)
    assert pay(client, 1000.0, LARGE).json()["paid_amount"] == 1000.0


def test_a_sign_off_records_who_and_when_and_pays_the_claim(client):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    claim = sign_off(client, claim_id=LARGE).json()
    assert (claim["status"], claim["paid_amount"]) == ("decided", 1500.0)
    assert claim["signed_off_by_name"] == "Dana Whitfield"
    assert claim["signed_off_at"]
    assert claim["paid_at"]


def test_a_second_sign_off_changes_nothing(client):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    paid = sign_off(client, claim_id=LARGE).json()
    assert sign_off(client, claim_id=LARGE).status_code == 409
    assert client.get(f"/api/claims/{LARGE}").json() == paid


WATCH = "CLM-1901"  # The only claim that asks for as much as $4,800.
OVER = (
    "A payment over $1,000.00 needs a handler's sign-off, which pays the claim itself."
)


def test_a_payment_over_the_limit_is_refused_whatever_the_claim(client):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    sign_off(client, claim_id=LARGE)
    for claim_id in [WATCH, "CLM-9999", LARGE]:
        response = pay(client, 4800.0, claim_id)
        assert response.status_code == 403
        assert response.json()["detail"] == OVER
    assert pay(client, 1500.0, LARGE).status_code == 403
    assert client.get(f"/api/claims/{LARGE}").json()["paid_amount"] == 1500.0


def test_the_limit_on_a_payment_is_the_setting(client):
    settings = client.get("/api/settings", headers=DANA).json()
    settings.pop("changes")
    body = {**settings, "approval_limit": 5000.0}
    assert client.put("/api/settings", json=body, headers=DANA).status_code == 200
    assert pay(client, 4800.0, WATCH).status_code == 409


def test_a_signed_off_claim_cannot_be_started_again_or_failed(client):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    sign_off(client, claim_id=LARGE)
    assert start(client, LARGE, "thread-2").status_code == 409
    failure = {"thread_id": "thread-1", "error": "Timeout"}
    response = client.post(f"/api/claims/{LARGE}/failure", json=failure)
    assert response.status_code == 409


def test_the_sign_off_calls_the_agent_once_it_is_saved(client, agent_calls):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    sign_off(client, claim_id=LARGE)
    assert agent_calls == [(LARGE, "decided")]


def test_sign_off_needs_a_claim_waiting_for_it(client):
    start(client)
    decide(client, "approve", 420.0)
    assert sign_off(client).status_code == 409


def test_sign_off_by_someone_who_isnt_a_handler(client):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    stranger = bearer(token("someone@example.com"))
    assert sign_off(client, stranger, LARGE).status_code == 401


@pytest.mark.parametrize(
    "path",
    ["start", "steps", "decision", "payment", "sign-off", "send-back", "take", "word"],
)
def test_unknown_claims_are_not_found(client, path):
    bodies = {
        "start": {"thread_id": "t"},
        "steps": {"thread_id": "t", "kind": "message", "name": "", "content": ""},
        "decision": complete("refer", 0),
        "payment": {"amount": 1},
        "sign-off": None,
        "send-back": {"note": "Look again."},
        "take": {"resuming": True},
        "word": None,
    }
    address = f"/api/claims/CLM-9999/{path}"
    response = client.post(address, json=bodies[path], headers=headers(address))
    assert response.status_code == 404


def test_steps_come_back_in_order_from_every_attempt(client):
    start(client, thread_id="thread-1")
    add_step(client, "thread-1", "get_claim")
    start(client, thread_id="thread-2")
    for name in ["get_claim", "decide_claim"]:
        assert add_step(client, "thread-2", name).status_code == 200
    steps = client.get("/api/claims/CLM-1001/steps", headers=DANA).json()
    assert [(s["thread_id"], s["name"]) for s in steps] == [
        ("thread-1", "get_claim"),
        ("thread-2", "get_claim"),
        ("thread-2", "decide_claim"),
    ]


def test_steps_come_only_from_the_worker_on_the_claim(client):
    assert add_step(client, "thread-1", "get_claim").status_code == 409
    start(client, thread_id="old")
    start(client, thread_id="new")
    assert add_step(client, "old", "get_claim").status_code == 409
    assert client.get("/api/claims/CLM-1001/steps", headers=DANA).json() == []


def test_a_claim_not_yet_started_has_no_steps(client):
    assert client.get("/api/claims/CLM-1001/steps", headers=DANA).json() == []


def test_sign_off_needs_a_handler_who_can_approve_over_the_limit(client, agent_calls):
    start(client, LARGE)
    decide(client, "approve", 1500.0, LARGE)
    response = sign_off(client, MARCUS, LARGE)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You can't sign off payouts over $1,000.00. Dana Whitfield can."
    )
    claim = client.get(f"/api/claims/{LARGE}").json()
    assert claim["status"] == "awaiting_sign_off"
    assert claim["signed_off_by"] is None
    assert agent_calls == []
