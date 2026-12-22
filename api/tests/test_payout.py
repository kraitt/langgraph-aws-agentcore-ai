import pytest

from api import db


def line(description, amount, kind, quantity=1):
    return {
        "description": description,
        "amount": amount,
        "quantity": quantity,
        "kind": kind,
        "nights": 0,
        "hours": 0,
    }


def payout(client, claim_id, benefit, lines, paid_by_others=0.0):
    return client.post(
        f"/api/claims/{claim_id}/payout",
        json={"benefit": benefit, "lines": lines, "paid_by_others": paid_by_others},
    )


MEDICAL = [line("Emergency room visit and cast", 3800.0, "expense")]


def test_a_baggage_claim_applies_the_item_and_cash_limits_then_the_deductible(
    client,
):
    lines = [
        line("Hard-shell suitcase", 400.0, "item"),
        line("Three T-shirts", 75.0, "item", quantity=3),
        line("Cash", 150.0, "cash"),
    ]
    result = payout(client, "CLM-1001", "baggage", lines, 100.0).json()
    assert result["calculation"] == [
        {"step": "Hard-shell suitcase, limited to $300.00", "amount": 300.0},
        {"step": "Three T-shirts", "amount": 75.0},
        {"step": "Cash, up to $100 in all", "amount": 100.0},
        {"step": "Less what others have paid or refunded", "amount": -100.0},
        {"step": "Less the deductible", "amount": -50.0},
    ]
    assert result["payout"] == 325.0
    assert result["needs_sign_off"] is False


def test_an_emergency_medical_payout_over_the_limit_needs_a_sign_off(client):
    result = payout(client, "CLM-1003", "emergency_medical", MEDICAL).json()
    assert result["payout"] == 3750.0
    assert result["needs_sign_off"] is True


def test_a_trip_cancellation_is_capped_at_the_trip_cost(client):
    lines = [line("Prepaid flights and hotel", 3500.0, "expense")]
    result = payout(client, "CLM-1001", "trip_cancellation", lines).json()
    assert result["calculation"][-1] == {
        "step": "Less the amount over the maximum of $3,100",
        "amount": -400.0,
    }
    assert result["payout"] == 3100.0


def test_electronics_plus_raises_the_limit_for_electronics(client):
    lines = [line("Laptop", 1400.0, "electronics")]
    result = payout(client, "CLM-1009", "baggage", lines).json()
    assert result["calculation"][0] == {
        "step": "Laptop, limited to $1,200.00",
        "amount": 1200.0,
    }


def test_the_approval_limit_comes_from_the_company_settings(client, monkeypatch):
    load = db.load

    def higher_limit(name):
        records = load(name)
        if name == "company.json":
            return {**records, "payout_approval_limit": 5000.0}
        return records

    monkeypatch.setattr(db, "load", higher_limit)
    db.seed()
    result = payout(client, "CLM-1003", "emergency_medical", MEDICAL).json()
    assert result["payout"] == 3750.0
    assert result["needs_sign_off"] is False


def test_an_unknown_claim_is_not_found(client):
    assert payout(client, "CLM-9999", "baggage", MEDICAL).status_code == 404


@pytest.mark.parametrize(
    ("benefit", "kind"), [("jewelry", "expense"), ("baggage", "souvenir")]
)
def test_an_unknown_benefit_or_kind_of_line_is_refused(client, benefit, kind):
    lines = [line("Something", 100.0, kind)]
    assert payout(client, "CLM-1001", benefit, lines).status_code == 422
