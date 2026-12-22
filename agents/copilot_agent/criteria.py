"""The three success criteria we agreed when the pilot started, checked in code. Every
figure comes from our records: the first two from a fresh evaluation of the whole
held-out set, the accuracy target from our settings, and the third from our app's count
of the claims paid over the approval limit. The model only writes around them."""

from typing import Any

from agents.copilot_agent import api, harness, waiting

STRAIGHT_THROUGH = 0.70
NO_FIGURE = "No figure"


def percent(value: float) -> str:
    return f"{value:.0%}"


def yes(met: bool | None) -> str:
    return {True: "Yes", False: "No", None: "Can't say"}[met]


def over_the_limit(payouts: dict[str, Any]) -> tuple[str, bool, str]:
    """The third criterion's figure, whether it's met, and why when nothing is paid."""
    paid, signed = payouts["paid_over_limit"], payouts["signed_off"]
    if paid == 0:
        return (
            "None paid over the limit yet",
            True,
            (
                " No claim has been paid over the approval limit yet, so none lacks a"
                " sign-off."
            ),
        )
    return f"{signed} of {paid} signed off", signed == paid, ""


def assess(
    measures: dict[str, Any] | None,
    why_not: str | None,
    accuracy_target: float,
    payouts: dict[str, Any],
) -> dict[str, Any]:
    """The criteria as a table, with whether all three are met. Without measures, the
    first two have no figure and the reason is given."""
    third, third_met, about_third = over_the_limit(payouts)
    if measures is None:
        straight, accurate = None, None
        figures = [NO_FIGURE, NO_FIGURE]
    else:
        straight = measures["straight_through"] >= STRAIGHT_THROUGH
        accurate = measures["accuracy"] >= accuracy_target
        figures = [percent(measures["straight_through"]), percent(measures["accuracy"])]
    rows = [
        (
            "Straight through",
            f"At least {percent(STRAIGHT_THROUGH)}",
            figures[0],
            straight,
        ),
        ("Accuracy", f"At least {percent(accuracy_target)}", figures[1], accurate),
        ("Over the limit", "Every payout over the limit signed off", third, third_met),
    ]
    table = "\n".join(
        [
            "| Criterion | Target | Figure | Met |",
            "|---|---|---|---|",
            *[
                f"| {name} | {target} | {figure} | {yes(met)} |"
                for name, target, figure, met in rows
            ],
        ]
    )
    met = [straight, accurate, third_met]
    if None in met:
        line = f"We can't yet say whether all three are met: {why_not}"
    elif all(met):
        line = "All three are met."
    else:
        line = "Not all three are met."
    return {
        "table": table,
        "all_met": None if None in met else all(met),
        "line": line + about_third,
        "measures": measures,
        "payouts_over_limit": payouts,
    }


def part_of_the_set(name: str, evaluation: dict[str, Any]) -> str | None:
    """Why an evaluation that finished has no figures for the whole set, if the agent
    couldn't complete all its claims."""
    left, count = evaluation["not_completed"], evaluation["claim_count"]
    if not left:
        return None
    return (
        f"{name} finished, but the agent couldn't complete {left} of its {count} claims"
        " because its model kept reaching a rate limit or timing out."
    )


def check(sign_in: str) -> dict[str, Any]:
    """Start an evaluation of the whole held-out set with the settings' claim agents,
    wait for it, and assess the three criteria."""
    settings = api.get_settings(sign_in)
    measures, why_not, run_id = None, None, None
    try:
        started = api.start_evaluation(
            sign_in, "held_out", False, settings["round_concurrency"]
        )
    except harness.Refused as refused:
        why_not = f"our app refused to start the evaluation: {refused.reason}"
    else:
        run_id = started["run_id"]
        run = waiting.wait(sign_in, run_id)
        why_not = waiting.unfinished(run)
        if why_not is None:
            evaluation = api.get_evaluation_measures(sign_in, run_id)
            why_not = part_of_the_set(waiting.name(run), evaluation)
            measures = None if why_not else evaluation["measures"]
    payouts = api.count_payouts_over_limit(sign_in)
    found = assess(measures, why_not, settings["objectives"]["accuracy"], payouts)
    return {"evaluation": run_id, **found}
