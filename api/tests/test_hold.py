"""Holding a payment the Gateway refused, for a handler's sign-off."""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.tests import records
from api.tests.tokens import DANA, MARCUS

LARGE = "CLM-1003"
REASON = "Tool Execution Denied: Tool call not allowed due to policy enforcement"


def hold(client, claim_id=LARGE, reason=REASON):
    return client.post(f"/api/claims/{claim_id}/hold", json={"reason": reason})


def decide(client, decision, payout, claim_id=LARGE):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "thread-1"})
    return records.decide(client, claim_id, decision, payout)


@pytest.fixture
def approved(client):
    """CLM-1003 approved for $1,500 under a limit of $5,000, and not yet paid."""
    settings = client.get("/api/settings", headers=DANA).json()
    settings.pop("changes")
    body = {**settings, "approval_limit": 5000.0}
    client.put("/api/settings", json=body, headers=DANA)
    assert decide(client, "approve", 1500.0).json()["status"] == "decided"
    return client


def test_a_hold_keeps_the_reason_and_waits_for_a_sign_off(approved):
    claim = hold(approved).json()
    assert (claim["status"], claim["payment_refused"]) == ("awaiting_sign_off", REASON)
    assert claim["paid_amount"] is None


def test_a_hold_sent_again_changes_nothing(approved):
    first = hold(approved).json()
    again = hold(approved, reason="Another reason")
    assert (again.status_code, again.json()) == (200, first)


def test_a_held_claim_is_paid_by_its_sign_off_alone(approved):
    hold(approved)
    refused = approved.post(f"/api/claims/{LARGE}/payment", json={"amount": 1500.0})
    assert refused.status_code == 403
    assert "needs a handler's sign-off" in refused.json()["detail"]
    signed = approved.post(f"/api/claims/{LARGE}/sign-off", headers=DANA).json()
    assert (signed["status"], signed["paid_amount"]) == ("decided", 1500.0)
    assert hold(approved).status_code == 409


def test_a_handler_who_cant_sign_off_is_told_why(approved):
    hold(approved)
    response = approved.post(f"/api/claims/{LARGE}/sign-off", headers=MARCUS)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You can't sign off a payment the Gateway refused. Dana Whitfield can."
    )


def test_only_an_approved_and_unpaid_claim_can_be_held(client):
    assert hold(client).status_code == 409  # Waiting.
    decide(client, "decline", 0)
    assert hold(client).status_code == 409  # Declined.
    decide(client, "approve", 420.0, "CLM-1001")
    client.post("/api/claims/CLM-1001/payment", json={"amount": 420.0})
    assert hold(client, "CLM-1001").status_code == 409  # Paid.


def test_a_payout_over_the_limit_already_waits(client):
    decide(client, "approve", 1500.0)
    assert hold(client).status_code == 409


def test_only_the_agents_key_can_hold_a_payment(approved):
    anonymous = TestClient(app)
    path = f"/api/claims/{LARGE}/hold"
    body = {"reason": REASON}
    assert anonymous.post(path, json=body, headers=DANA).status_code == 401
    assert anonymous.post(path, json=body).status_code == 401


def test_the_hold_stays_out_of_the_agents_api_document(client):
    paths = client.get("/api/agent/openapi.json").json()["paths"]
    assert not [path for path in paths if path.endswith("/hold")]
