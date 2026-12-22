"""The scoreboard: the lab's measures of an evaluation, from our own records. Each
copy is scored beside the handler's decision on the claim it copies, and a copy the
agent left for a handler counts as a referral with a payout of 0. One it hasn't decided
isn't scored: it has no mistake cost or grade and isn't in the accuracies or straight
through, while the evaluation runs or once it has finished without completing it. Only
an evaluation that was stopped counts those as referrals too. The judge's grades, and
what they cost, are added from those it has recorded: a claim's soon after it's decided,
or else at the finish."""

from collections.abc import Mapping
from datetime import datetime
from statistics import mean
from typing import Any

from api import store
from api.models import (
    Decision,
    Grade,
    Measures,
    Run,
    RunClaim,
    ScoredClaim,
    ScoredEvaluation,
)

WRONGFUL_DECLINE = 1500.0
NEEDLESS_REFERRAL = 50.0
UNWORKED = {"waiting", "in_progress"}


def answer(claim: RunClaim) -> tuple[Decision, float]:
    """The agent's decision and payout, with an undecided claim as a referral."""
    if claim.decision is None or claim.payout is None:
        return "refer", 0.0
    return claim.decision, claim.payout


def is_right(decision: Decision, payout: float, expected: Mapping[str, Any]) -> bool:
    """The decision matches the handler's and the payout is within a dollar."""
    return decision == expected["decision"] and abs(payout - expected["payout"]) <= 1


def mistake_cost(
    decision: Decision, payout: float, expected: Mapping[str, Any]
) -> float:
    """What the agent's decision costs UnderCover, against the handler's."""
    if decision == expected["decision"]:
        return abs(payout - expected["payout"]) if decision == "approve" else 0.0
    if decision == "decline":
        return WRONGFUL_DECLINE
    if decision == "approve":
        return payout
    return NEEDLESS_REFERRAL


def score_claim(
    claim: RunClaim,
    copy_of: str,
    reason: str | None,
    expected: Mapping[str, Any],
    grade: Grade | None = None,
) -> ScoredClaim:
    decision, payout = answer(claim)
    return ScoredClaim(
        claim_id=claim.claim_id,
        copy_of=copy_of,
        status=claim.status,
        handler_decision=expected["decision"],
        handler_payout=expected["payout"],
        decision=claim.decision,
        payout=claim.payout,
        reason=reason,
        right=is_right(decision, payout, expected),
        mistake_cost=mistake_cost(decision, payout, expected),
        cost=claim.cost,
        seconds=claim.seconds,
        grade=grade,
    )


def unworked_unscored(scored: list[ScoredClaim]) -> list[ScoredClaim]:
    """An evaluation's claims, where one the agent hasn't decided costs nothing and has
    no grade, though records from before may hold an F for it."""
    return [
        claim.model_copy(update={"mistake_cost": 0.0, "grade": None})
        if claim.status in UNWORKED
        else claim
        for claim in scored
    ]


def share(found: list[bool]) -> float:
    """The share that are true, or 0 with none."""
    return sum(found) / len(found) if found else 0.0


def measures(run: Run, scored: list[ScoredClaim]) -> Measures:
    """The measures for a whole evaluation, from its scored claims and its totals. The
    accuracies and straight through are of the claims worked, unless it was stopped."""
    count = len(scored)
    worked = [
        claim
        for claim in scored
        if run.status == "stopped" or claim.status not in UNWORKED
    ]
    decisions = [claim.decision or "refer" for claim in worked]
    matches = [d == c.handler_decision for d, c in zip(decisions, worked, strict=True)]
    run_seconds = None
    if run.finished_at:
        finished = datetime.fromisoformat(run.finished_at)
        run_seconds = (
            finished - datetime.fromisoformat(run.started_at)
        ).total_seconds()
    return Measures(
        decision_accuracy=share(matches),
        accuracy=share([claim.right for claim in worked]),
        cost_of_mistakes=round(sum(claim.mistake_cost for claim in scored), 2),
        straight_through=share([d != "refer" for d in decisions]),
        cost_per_claim=run.cost / count,
        seconds_per_claim=run.seconds / count,
        run_seconds=run_seconds,
        grade=average_grade(scored),
    )


def average_grade(scored: list[ScoredClaim]) -> float | None:
    """The average score of the claims the judge graded, or None with none."""
    found = [claim.grade.score for claim in scored if claim.grade]
    return mean(found) if found else None


def copies_of(run: Run) -> dict[str, dict[str, Any]]:
    """An evaluation's copies by key, each with the handler's decision on the claim it
    copies, which is also read by key."""
    keys = [{"claim_id": claim.claim_id} for claim in run.claims]
    copies = store.get_many("claims", keys)
    originals = [{"claim_id": copy["copy_of"]} for copy in copies]
    expected = {
        d["claim_id"]: d for d in store.get_many("handler_decisions", originals)
    }
    return {
        copy["claim_id"]: {**copy, "expected": expected[copy["copy_of"]]}
        for copy in copies
    }


def sides(
    copy: Mapping[str, Any], expected: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The handler's decision on the claim a copy copies and the agent's on the copy,
    for the judge."""
    fields = ["decision", "reason", "section"]
    agent = {field: copy.get(field) for field in fields}
    return expected["data"], {"claim_id": copy["claim_id"], **agent}


def graded(run: Run) -> dict[str, Grade]:
    """The grades the judge has recorded for an evaluation's copies, by claim."""
    keys = [{"claim_id": claim.claim_id} for claim in run.claims]
    return {
        item["claim_id"]: Grade.model_validate(item)
        for item in store.get_many("grades", keys)
    }


def judging(run: Run) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Each of an evaluation's copies that has no grade yet, with the handler's decision
    on the claim it copies and the agent's, for the judge. One the agent hasn't
    completed has nothing to grade."""
    copies = copies_of(run)
    unworked = {claim.claim_id for claim in run.claims if claim.status in UNWORKED}
    return [
        (claim_id, *sides(copies[claim_id], copies[claim_id]["expected"]))
        for claim_id in sorted(copies.keys() - graded(run).keys() - unworked)
    ]


def grades(run_id: str, given: list[tuple[str, Grade | None]]) -> list[dict[str, Any]]:
    """The writes of the judge's grades, for a transaction."""
    return [
        store.write(
            "grades", {"claim_id": claim_id, "run_id": run_id, **grade.model_dump()}
        )
        for claim_id, grade in given
        if grade
    ]


def score(run: Run) -> ScoredEvaluation:
    """An evaluation with its measures and each copy beside the handler's decision."""
    copies, found = copies_of(run), graded(run)
    scored = [
        score_claim(
            claim,
            copies[claim.claim_id]["copy_of"],
            copies[claim.claim_id].get("reason"),
            copies[claim.claim_id]["expected"]["data"],
            found.get(claim.claim_id),
        )
        for claim in run.claims
    ]
    if run.status != "stopped":
        scored = unworked_unscored(scored)
    unworked = sum(claim.status in UNWORKED for claim in scored)
    return ScoredEvaluation.model_validate(
        {
            **run.model_dump(exclude={"claims", "summary", "kind"}),
            "claim_count": len(scored),
            "not_completed": unworked if run.status == "finished" else 0,
            "judge_cost": sum(grade.cost for grade in found.values()),
            "measures": measures(run, scored),
            "claims": scored,
        }
    )
