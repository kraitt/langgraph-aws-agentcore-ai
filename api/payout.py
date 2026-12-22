"""UnderCover's payout rules for an approved claim.

The rules come from section 10 of the policy wording, the plans in the payout_rules
table and sections 6, 7 and 10 of the claims manual. The approval limit comes from the
settings.
"""

from math import ceil, inf
from typing import Any

from api import store
from api.models import Benefit, CalculationStep, Line, Payout

CASH_LIMIT = 100.0
HOTEL_NIGHT_LIMIT = 350.0
MEALS_PER_TRAVELER_PER_DAY = 35.0

BENEFIT_MAXIMUM = {
    "trip_cancellation": "trip_cancellation_max",
    "trip_interruption": "trip_cancellation_max",
    "trip_delay": "trip_delay_max",
    "baggage_delay": "baggage_delay_max",
    "baggage": "baggage_max",
    "passport": "passport_max",
    "emergency_medical": "emergency_medical_max",
}

type PolicyRecord = dict[str, Any]
type Rules = dict[str, Any]


def rules() -> Rules:
    """The plans, the add-ons and the benefits the deductible applies to."""
    return store.found("payout_rules", "Payout rules", id="current")["data"]


def plan(rules: Rules, name: str) -> dict[str, Any]:
    """One plan's figures."""
    return next(each for each in rules["plans"] if each["plan"] == name)


def electronics_plus_limit(rules: Rules) -> float:
    add_ons = {each["add_on"]: each for each in rules["add_ons"]}
    return add_ons["electronics_plus"]["electronics_per_item_limit"]


def step(description: str, amount: float) -> CalculationStep:
    """One line of the calculation, rounded to the cent."""
    return CalculationStep(step=description, amount=round(amount, 2))


def limit_for(line: Line, policy: PolicyRecord, rules: Rules) -> float:
    """The most UnderCover pays for one line, or infinity when it has no limit."""
    per_item_limit = plan(rules, policy["plan"])["per_item_limit"]
    travelers = len(policy["travelers"])
    match line.kind:
        case "item":
            return per_item_limit * line.quantity
        case "electronics":
            per_item = (
                electronics_plus_limit(rules)
                if "electronics_plus" in policy["add_ons"]
                else per_item_limit
            )
            return per_item * line.quantity
        case "hotel":
            rooms = ceil(travelers / 2)
            return HOTEL_NIGHT_LIMIT * rooms * line.nights
        case "meals_without_receipts":
            days = ceil(line.hours / 24)
            return MEALS_PER_TRAVELER_PER_DAY * travelers * days
        case _:
            return inf


def eligible_amount(line: Line, policy: PolicyRecord, rules: Rules) -> CalculationStep:
    """The step for one line: the amount claimed, or its limit if that is lower."""
    limit = limit_for(line, policy, rules)
    if line.amount > limit:
        return step(f"{line.description}, limited to ${limit:,.2f}", limit)
    return step(line.description, line.amount)


def benefit_maximum(policy: PolicyRecord, benefit: Benefit, rules: Rules) -> float:
    """The most the plan pays for a benefit; for Trip Cancellation and Interruption,
    also capped at the trip cost."""
    maximum = plan(rules, policy["plan"])[BENEFIT_MAXIMUM[benefit]]
    if benefit in ("trip_cancellation", "trip_interruption"):
        return min(maximum, policy["trip"]["trip_cost"])
    return maximum


def work_out_payout(  # noqa: PLR0913, PLR0917 - each is part of the sum
    policy: PolicyRecord,
    rules: Rules,
    benefit: Benefit,
    lines: list[Line],
    paid_by_others: float,
    approval_limit: float,
) -> Payout:
    """Work out the payout on an approved claim, following section 10 of the wording,
    step by step, and whether it needs a handler's sign-off."""
    calculation = [
        eligible_amount(line, policy, rules) for line in lines if line.kind != "cash"
    ]
    cash = sum(line.amount for line in lines if line.kind == "cash")
    if cash:
        calculation.append(
            step(f"Cash, up to ${CASH_LIMIT:,.0f} in all", min(cash, CASH_LIMIT))
        )
    total = sum(entry.amount for entry in calculation)

    if paid_by_others:
        calculation.append(
            step("Less what others have paid or refunded", -paid_by_others)
        )
        total -= paid_by_others

    if benefit in rules["deductible_applies_to"] and total > 0:
        deductible = min(plan(rules, policy["plan"])["deductible"], total)
        if deductible:
            calculation.append(step("Less the deductible", -deductible))
            total -= deductible

    maximum = benefit_maximum(policy, benefit, rules)
    if total > maximum:
        calculation.append(
            step(
                f"Less the amount over the maximum of ${maximum:,.0f}", maximum - total
            )
        )
        total = maximum

    if total < 0:
        calculation.append(step("Nothing is left to pay", -total))
        total = 0.0

    payout = round(total, 2)
    return Payout(
        calculation=calculation, payout=payout, needs_sign_off=payout > approval_limit
    )
