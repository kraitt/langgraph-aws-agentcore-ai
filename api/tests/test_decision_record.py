"""A complete decision record, as claims manual section 14 asks for one."""

import pytest

from api.tests.records import MAKER, complete, decide
from api.tests.tokens import DANA

NAMED = "Claims manual section 14"


def start(client, claim_id="CLM-1001", thread_id="thread-1"):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})


def calculate(client, amount=420.0, claim_id="CLM-1001"):
    line = {"description": "Hotel", "amount": amount, "kind": "expense"}
    body = {
        "benefit": "trip_delay",
        "lines": [{**line, "quantity": 1, "nights": 0, "hours": 0}],
        "paid_by_others": 0.0,
    }
    return client.post(f"/api/claims/{claim_id}/payout", json=body).json()


def approve(client, payout=420.0):
    body = complete("approve", payout)
    return client.post("/api/claims/CLM-1001/decision", json=body)


def refused(response, *missing):
    """Whether the response refuses a record, naming section 14 and what's missing."""
    detail = response.json()["detail"]
    return (
        response.status_code == 422
        and detail.startswith(NAMED)
        and all(each in detail for each in missing)
    )


@pytest.mark.parametrize("claim_id", ["CLM-1001", "CLM-1002", "CLM-9999"])
@pytest.mark.parametrize(
    ("changes", "missing"),
    [
        ({"reason": " "}, ["a reason"]),
        ({"section": ""}, ["the section relied on"]),
        ({"decided_by": "\n"}, ["who made the decision"]),
        ({"reason": "", "decided_by": ""}, ["a reason", "who made the decision"]),
        ({"decision": "approve"}, ["an approval", "above zero"]),
        ({"decision": "refer", "payout": 243.0}, ["a refer", "payout of 0"]),
    ],
)
def test_a_record_that_falls_short_is_refused_on_any_claim(
    client, claim_id, changes, missing
):
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "decline", 0)
    body = {**complete("decline", 0), **changes}
    response = client.post(f"/api/claims/{claim_id}/decision", json=body)
    assert refused(response, *missing)


def test_an_approval_needs_a_calculation(client):
    start(client)
    assert refused(approve(client), "calculation")
    assert client.get("/api/claims/CLM-1001").json()["status"] == "in_progress"
    calculate(client)
    assert approve(client).json()["status"] == "decided"


def test_an_approval_pays_what_the_calculation_comes_to(client):
    start(client)
    calculate(client, 400.0)
    assert refused(approve(client, 420.0), "$400.00", "$420.00")
    calculate(client, 420.0)
    assert approve(client, 420.0).json()["payout"] == 420.0


def test_a_calculation_from_an_earlier_attempt_doesnt_count(client):
    start(client)
    calculate(client)
    start(client, thread_id="thread-2")
    assert refused(approve(client), "calculation")
    calculate(client)
    assert approve(client).json()["status"] == "decided"


def test_an_approvals_record_is_complete(client):
    start(client)
    calculate(client, 100.0)
    worked_out = calculate(client)
    recorded = approve(client).json()
    assert recorded["calculation"] == {
        "lines": worked_out["calculation"],
        "payout": worked_out["payout"],
    }
    assert recorded["decided_by"] == MAKER
    assert recorded["section"] == "Section 3, Trip Delay"
    assert recorded["manual_version"] == "2026.2"
    assert recorded["decided_at"]
    assert "latest_calculation" not in recorded


def test_a_later_calculation_leaves_the_record_alone(client):
    start(client)
    calculate(client)
    recorded = approve(client).json()
    calculate(client, 10.0)
    after = client.get("/api/claims/CLM-1001").json()
    assert after["calculation"] == recorded["calculation"]


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_a_decline_or_a_referral_has_no_calculation(client, decision):
    start(client)
    calculate(client)
    body = complete(decision, 0)
    recorded = client.post("/api/claims/CLM-1001/decision", json=body).json()
    assert recorded["calculation"] is None
    assert recorded["decided_by"] == MAKER


def test_a_sign_off_adds_who_and_when(client):
    start(client, "CLM-1003")
    held = decide(client, "CLM-1003", "approve", 1500.0).json()
    assert (held["signed_off_by"], held["signed_off_at"]) == (None, None)
    signed = client.post("/api/claims/CLM-1003/sign-off", headers=DANA).json()
    assert signed["signed_off_by_name"] == "Dana Whitfield"
    assert signed["signed_off_at"]
    for part in ["calculation", "decided_by", "section", "manual_version"]:
        assert signed[part] == held[part]
