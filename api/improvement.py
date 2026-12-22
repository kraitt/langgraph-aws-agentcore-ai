"""Rounds of improvement, as the backend records them: a version's scores, the rule
that keeps a version or rolls it back, a round's spending and the estimate for its
evaluations, where a round has got to, and the improver's view of the results.

The rule is the Week 2 Day 5 lab's compare and keep_or_roll_back, in its words. The
improver sees the evaluation set's claims beside the handlers' decisions, and only
the scores of the held-out set.

A round names its runs, so a stop or a verdict reads them by key, never from an index.
Each change to a round is a write conditioned on the revision it was read with."""

import uuid
from collections import Counter
from operator import itemgetter
from statistics import mean
from typing import Any

from boto3.dynamodb.conditions import Key
from fastapi import HTTPException

from api import configuration, judge, prompts, scoring, store
from api.db import now
from api.models import (
    AllowedModel,
    Handler,
    ModelChoice,
    NewProposal,
    Proposal,
    ProposalTool,
    Round,
    RoundDecision,
    Run,
    ScoredClaim,
    Scores,
    SettingValues,
    from_item,
)
from api.store import Item

SETS = ("evaluation", "held_out")
DIFFERENCES = ("accuracy", "grade")
FRACTIONS = ("cost_per_claim", "seconds_per_claim")
RULE = (
    "A new version is kept when it meets the objectives, at least one score "
    "improves by more than the noise and none gets worse by more than the tolerance"
)
OPEN = ("working", "waiting")
FIRST_EVALUATIONS = ("evaluation", "held_out", "held_out")
WEAKEST = 5
# The prompt each tool proposes a text for, and the argument that holds the text.
TEXTS: dict[ProposalTool, tuple[prompts.Name, str]] = {
    "propose_change": ("claim", "instructions"),
    "propose_recipe": ("recipe", "recipe"),
}
DRAFT_CHANGED = (
    "The prompt's draft in Amazon Bedrock has changed since the improver proposed it."
    " Reject the proposal, and the improver can propose again."
)


def compare(new: Scores, old: Scores, settings: SettingValues) -> tuple[list, list]:
    """Which scores got better by more than the noise, and which got worse by more
    than the tolerance: accuracy and the grade as a difference, cost and time as a
    fraction of the old value."""
    better, worse = [], []
    noise, tolerance = settings.noise, settings.tolerance
    for name in DIFFERENCES:
        before, after = getattr(old, name), getattr(new, name)
        if before is None or after is None:
            continue
        if after > before + getattr(noise, name):
            better.append(name)
        if after < before - getattr(tolerance, name):
            worse.append(name)
    for name in FRACTIONS:
        before, after = getattr(old, name), getattr(new, name)
        if after < before * (1 - getattr(noise, name)):
            better.append(name)
        if after > before * (1 + getattr(tolerance, name)):
            worse.append(name)
    return better, worse


def keep_or_roll_back(
    new: Scores | None, old: Scores | None, settings: SettingValues
) -> tuple[bool, str]:
    """Keep a new version on its held-out scores against the current version's."""
    if new is None or new.grade is None:
        return False, "it has no grade" if new else "it has no held-out scores"
    objectives = settings.objectives
    missed = [
        name
        for name in ("accuracy", "grade")
        if getattr(new, name) < getattr(objectives, name)
    ]
    if missed:
        return False, f"it missed the objectives on {', '.join(missed)}"
    if old is None:
        return True, "it met the objectives, with no scores before it"
    better, worse = compare(new, old, settings)
    if worse:
        return False, f"{', '.join(worse)} got worse"
    if not better:
        return False, "no score improved by more than the noise"
    return True, f"{', '.join(better)} improved"


def evaluations() -> list[Item]:
    """Every evaluation in order. The index lists them, which it has long done for any
    that has finished, and a read by key gives where each stands now."""
    listed = store.query("runs", Key("kind").eq("evaluation"), index="by_kind")
    found = store.get_many("runs", [store.key("runs", run) for run in listed])
    return sorted(found, key=itemgetter("number"))


def counted(run: Item, version: int, eval_set: str) -> bool:
    """Whether a run is a finished whole-set evaluation a round ran on a version, on
    one set, with every claim completed. Records from before may hold one without."""
    return (
        run["version"] == version
        and run.get("eval_set") == eval_set
        and run["status"] == "finished"
        and not run.get("tiny")
        and "round_id" in run
        and not run["summary"]["in_progress"]
    )


def counted_runs(
    version: int, eval_set: str, chosen: ModelChoice | None = None
) -> list[str]:
    """The finished whole-set evaluations rounds ran on a version, on one set, that one
    judge graded, since two may not grade alike: the one chosen, or the latest's."""
    runs = [run for run in evaluations() if counted(run, version, eval_set)]
    if chosen is None and runs:
        chosen = judge.of(runs[-1])
    return [run["run_id"] for run in runs if judge.of(run) == chosen]


def scores(
    version: int, eval_set: str, chosen: ModelChoice | None = None
) -> Scores | None:
    """A version's averages on one set, by the judge chosen or else its latest, or None
    before any evaluation counts."""
    from api.main import find_run  # noqa: PLC0415 - main imports this module

    found = [
        scoring.score(find_run(run_id)).measures
        for run_id in counted_runs(version, eval_set, chosen)
    ]
    if not found:
        return None
    graded = [m.grade for m in found if m.grade is not None]
    return Scores(
        runs=len(found),
        accuracy=mean(m.accuracy for m in found),
        grade=mean(graded) if graded else None,
        cost_per_claim=mean(m.cost_per_claim for m in found),
        seconds_per_claim=mean(m.seconds_per_claim for m in found),
        decision_accuracy=mean(m.decision_accuracy for m in found),
        cost_of_mistakes=mean(m.cost_of_mistakes for m in found),
        straight_through=mean(m.straight_through for m in found),
    )


def round_runs(found: Item) -> list[Item]:
    """The runs a round has created, by key, in order."""
    keys = [{"run_id": run_id} for run_id in found["runs"]]
    return sorted(store.get_many("runs", keys), key=itemgetter("number"))


def by_run(table: str, run_id: str) -> list[Item]:
    """A run's model calls, work times or grades."""
    return store.query(table, Key("run_id").eq(run_id), index="by_run")


def spent(found: Item) -> float:
    """A round's improver calls, its evaluations' claim agents and its judge calls."""
    calls = store.query("improver_calls", Key("round_id").eq(found["round_id"]))
    return sum(call["cost"] for call in calls) + sum(
        item["cost"]
        for run_id in found["runs"]
        for table in ["model_calls", "grades"]
        for item in by_run(table, run_id)
    )


def settings_of(found: Item) -> SettingValues:
    return SettingValues.model_validate(found["settings"])


def models_of(found: Item) -> list[AllowedModel]:
    return [AllowedModel.model_validate(m) for m in found["models"]]


def left(found: Item) -> float:
    return settings_of(found).round_spending_limit - spent(found)


def may_start(run: Run) -> bool:
    """Whether a run may start another claim: not once it's stopped or cancelled, or its
    round has spent its limit."""
    if run.status != "running" or run.cancelling:
        return False
    return run.round_id is None or left(find_round(run.round_id)) > 0


def highest_cost_per_claim(model: str) -> float | None:
    """The highest cost per claim of any evaluation on a model, its judge's included."""
    found = []
    for run in evaluations():
        if run["model"] != model or not run["claims"]:
            continue
        calls = by_run("model_calls", run["run_id"])
        if calls:
            spent = [*calls, *by_run("grades", run["run_id"])]
            found.append(sum(item["cost"] for item in spent) / len(run["claims"]))
    return max(found) if found else None


def price_ratio(models: list[AllowedModel], new: str, old: str) -> float:
    """How much dearer one model is than another: the larger of the ratios of their
    input and output prices."""
    prices = {m.model: m for m in models}
    if new not in prices or old not in prices:
        return 1.0
    ratios = [
        prices[new].input_price / prices[old].input_price
        if prices[old].input_price
        else 1.0,
        prices[new].output_price / prices[old].output_price
        if prices[old].output_price
        else 1.0,
    ]
    return max(ratios)


def estimate(found: Item, model: str) -> float:
    """What the three evaluations of a version could cost: each one's claims times
    the highest cost per claim seen for its model, or, for a model with no runs
    yet, the round's starting model's scaled by their prices."""
    per_claim = highest_cost_per_claim(model)
    if per_claim is None:
        before = configuration.find_version(found["version_before"])["model"]
        per_claim = (highest_cost_per_claim(before) or 0.0) * price_ratio(
            models_of(found), model, before
        )
    sizes = Counter(item["eval_set"] for item in store.scan("handler_decisions"))
    count = sum(sizes.get(eval_set, 0) for eval_set in FIRST_EVALUATIONS)
    return count * per_claim


def find_round(round_id: str) -> Item:
    return store.found("rounds", "Round", round_id=round_id)


def check_open(round_id: str) -> Item:
    """The round, unless it's stopped or finished, which is a 409."""
    found = find_round(round_id)
    if found["status"] not in OPEN:
        raise HTTPException(409, f"Round {found['number']} is {found['status']}")
    return found


def with_run(found: Item, run_id: str) -> Item:
    """The write that adds a run to the round's, which holds only if no one has changed
    the round since it was read."""
    return store.revised("rounds", {**found, "runs": [*found["runs"], run_id]})


def add_round(round_id: str, handler_id: str) -> list[Item]:
    """The writes of a new round, numbered, with the settings, models, recipe and
    version as they stand."""
    number, numbering = store.numbered("rounds")
    settings = configuration.current_settings()
    at = now()
    started = {
        "round_id": round_id,
        "number": number,
        "status": "working",
        "recipe_version": latest_recipe(),
        "settings": settings.model_dump(exclude={"changes"}),
        "models": [m.model_dump() for m in configuration.allowed_models()],
        "version_before": configuration.current_version().version,
        "decisions": [],
        "runs": [],
        "started_by": handler_id,
        "started_at": at,
        "heard_at": at,
        "revision": 0,
    }
    return [store.write("rounds", started, store.new("round_id")), numbering]


def record_proposal(round_id: str, body: NewProposal) -> None:
    """Record a proposal, which the round waits on a handler for. Its text becomes the
    draft of its prompt in Bedrock, and the round keeps only the text's digest."""
    check_open(round_id)
    prompt, field = TEXTS[body.tool]
    args = dict(body.args)
    words = str(args.pop(field, ""))
    prompts.draft(prompt, words)
    proposal = Proposal(
        tool=body.tool,
        args=args,
        proposal_id=str(uuid.uuid4()),
        prompt_digest=prompts.digest(words),
    )
    store.retrying(
        lambda: store.change(
            "rounds",
            check_open(round_id),
            status="waiting",
            proposal=proposal.model_dump(),
        )
    )


def drafted(proposal: dict[str, Any]) -> str | None:
    """A waiting proposal's text, the draft of its prompt, or None when someone has
    changed the draft since."""
    prompt, _ = TEXTS[proposal["tool"]]
    words = prompts.read(prompt)
    same = words is not None and prompts.digest(words) == proposal.get("prompt_digest")
    return words if same else None


def check_draft(found: Item) -> None:
    """Refuse to approve a proposal whose text isn't the one the improver proposed."""
    if drafted(found["proposal"]) is None:
        raise HTTPException(409, DRAFT_CHANGED)


def record_review(
    found: Item, handler: Handler, decision: str, reason: str | None
) -> tuple[str, Item]:
    """The proposal's id, and the write that records a handler's review of the
    proposal a round waits on, which sets the round to work again."""
    proposal = Proposal.model_validate(found["proposal"])
    reviewed = {
        **proposal.model_dump(),
        "decision": decision,
        "reason": reason,
        "handler_id": handler.handler_id,
        "handler_name": handler.name,
        "decided_at": now(),
    }
    changed = {
        **found,
        "status": "working",
        "proposal": None,
        "decisions": [*found["decisions"], reviewed],
        "heard_at": now(),
    }
    return proposal.proposal_id, store.revised("rounds", changed)


def clear_review(round_id: str, proposal_id: str) -> None:
    """Put a proposal back to waiting for a review, if its review is still what the
    round is working on."""

    def clearing() -> None:
        found = find_round(round_id)
        *earlier, last = found["decisions"]
        if found["status"] != "working" or last["proposal_id"] != proposal_id:
            return
        store.change(
            "rounds",
            found,
            status="waiting",
            proposal=Proposal.model_validate(last).model_dump(),
            decisions=earlier,
        )

    store.retrying(clearing)


def first_wanted(found: Item) -> int:
    """How many first evaluations a round runs: those its version lacked by the round's
    judge."""
    chosen = judge.of(found["settings"])
    have = Counter(
        run["eval_set"]
        for run in evaluations()
        if counted(run, found["version_before"], run["eval_set"])
        and run["round_id"] != found["round_id"]
        and judge.of(run) == chosen
    )
    return sum(
        max(0, FIRST_EVALUATIONS.count(eval_set) - have.get(eval_set, 0))
        for eval_set in SETS
    )


def stage(found: Item) -> str:
    """Where a round has got to, worked out from its records and its runs."""
    if found["status"] in ("stopped", "finished"):
        return str(found["status"]).capitalize()
    if found["status"] == "waiting":
        proposal = found.get("proposal")
        tool = proposal["tool"] if proposal else "propose_change"
        what = "recipe" if tool == "propose_recipe" else "change"
        return f"A {what} waiting for approval"
    runs = round_runs(found)
    versions = [run["version"] for run in runs]
    tried = found.get("version_tried")
    if tried is not None and "verdict" not in found and tried in versions:
        return f"Evaluations of version {tried}, {min(versions.count(tried), 3)} of 3"
    before = found["version_before"]
    wanted = first_wanted(found)
    started = versions.count(before)
    running = any(r["version"] == before and r["status"] == "running" for r in runs)
    if tried is None and wanted and (started < wanted or running):
        return f"First evaluations, {min(max(started, 1), wanted)} of {wanted}"
    return "The improver is working"


def as_round(found: Item) -> Round:
    waiting = found.get("proposal") if found["status"] == "waiting" else None
    words = drafted(waiting) if waiting else None
    before = text_before(found, waiting["tool"]) if waiting else None
    cost = spent(found)
    settings = settings_of(found)
    return from_item(
        Round,
        {
            **found,
            "stage": stage(found),
            "proposal_diff": configuration.diff(before, words),
            "draft_changed": waiting is not None and words is None,
            "started_by_name": configuration.names().get(found.get("started_by", "")),
            "cost": cost,
            "left": settings.round_spending_limit - cost,
        },
    )


def text_before(found: Item, tool: ProposalTool) -> str | None:
    """The text that a round's proposal would change."""
    if tool == "propose_change":
        version = configuration.find_version(found["version_before"])
        return prompts.text("claim", version)
    number = found["recipe_version"]
    recipe = store.found("recipes", "Recipe version", version=number)
    return prompts.text("recipe", recipe)


def latest_recipe() -> int:
    return max(recipe["version"] for recipe in store.scan("recipes"))


def approved(found: Item, tool: str, words: str) -> RoundDecision:
    """The round's latest decision, if it approved a proposal of this tool with this
    text; any other state is a 409, so nothing takes effect without a handler."""
    decisions = [RoundDecision.model_validate(d) for d in found["decisions"]]
    if found["status"] != "working" or not decisions:
        raise HTTPException(409, "No proposal has been approved")
    last = decisions[-1]
    if last.decision != "approve" or last.tool != tool:
        raise HTTPException(409, "No proposal of this kind has been approved")
    if last.prompt_digest != prompts.digest(words):
        raise HTTPException(409, "This isn't the text that was approved")
    return last


def rolled_back(found: Item, why: str) -> tuple[Item, list[Item]]:
    """The round with the version it's trying rolled back, with the reason, and the
    write that rolls the version back; or the round as it is, and no write, when it
    has no version waiting for its verdict."""
    tried = found.get("version_tried")
    if tried is None or "verdict" in found:
        return found, []
    version = configuration.find_version(tried)
    return {**found, "verdict": "rolled_back", "why": why}, [
        store.write("configurations", {**version, "status": "rolled_back"})
    ]


def beside_handler(scored: list[ScoredClaim]) -> list[dict[str, Any]]:
    """Each claim with the agent's answer beside the handler's and the judge's grade."""
    keys = [{"claim_id": claim.claim_id} for claim in scored]
    sections = {c["claim_id"]: c.get("section") for c in store.get_many("claims", keys)}
    originals = [{"claim_id": claim.copy_of} for claim in scored]
    decisions = {
        d["claim_id"]: d["data"] for d in store.get_many("handler_decisions", originals)
    }
    found = []
    for claim in scored:
        expected = decisions[claim.copy_of]
        grade = claim.grade
        found.append(
            {
                "claim_id": claim.copy_of,
                "agent": {
                    "decision": claim.decision,
                    "payout": claim.payout,
                    "reason": claim.reason,
                    "section": sections[claim.claim_id],
                },
                "handler": {
                    "decision": expected["decision"],
                    "payout": expected["payout"],
                    "reason": expected["reason"],
                    "reference": expected["reference"],
                },
                "judge": {
                    "grade": round(grade.score, 2),
                    "letter": grade.letter,
                    "same_grounds": round(grade.same_grounds, 2),
                    "same_section": round(grade.same_section, 2),
                }
                if grade
                else None,
            }
        )
    return found


def evaluation_set_results(version: int, chosen: ModelChoice) -> dict[str, Any]:
    """The claims of the version's latest counted run on the evaluation set it got
    wrong, and the five right ones with the lowest grades."""
    from api.main import find_run  # noqa: PLC0415 - main imports this module

    run_ids = counted_runs(version, "evaluation", chosen)
    if not run_ids:
        return {"wrong": [], "explained_least_well": []}
    scored = scoring.score(find_run(run_ids[-1])).claims
    wrong = [claim for claim in scored if not claim.right]
    right = sorted(
        (claim for claim in scored if claim.right and claim.grade),
        key=lambda claim: claim.grade.score if claim.grade else 0.0,
    )[:WEAKEST]
    return {
        "wrong": beside_handler(wrong),
        "explained_least_well": beside_handler(right),
    }


def all_rounds() -> list[Item]:
    """Every round, in order: a handful, read whole."""
    return sorted(store.scan("rounds"), key=itemgetter("number"))


def earlier_rounds(round_id: str) -> list[dict[str, Any]]:
    found = []
    for earlier in all_rounds():
        if earlier["round_id"] == round_id or earlier["status"] in OPEN:
            continue
        tried = (
            configuration.find_version(earlier["version_tried"])
            if "version_tried" in earlier
            else None
        )
        found.append(
            {
                "round": earlier["number"],
                "recipe_version": earlier["recipe_version"],
                "version": earlier.get("version_tried"),
                "model": tried["model"] if tried else None,
                "reasoning_effort": tried["reasoning_effort"] if tried else None,
                "reason": earlier.get("reason"),
                "verdict": earlier.get("verdict"),
                "why": earlier.get("why"),
                "held_out_before": earlier.get("scores_before"),
                "held_out_after": earlier.get("scores_after"),
            }
        )
    return found


def results(round_id: str) -> dict[str, Any]:
    """The improver's view: the lab's read_results, from the backend's records."""
    found = find_round(round_id)
    current = configuration.current_version()
    settings = settings_of(found)
    chosen = judge.of(found["settings"])
    return {
        "current_version": current.model_dump(),
        "scores": {
            eval_set: (
                s.model_dump()
                if (s := scores(current.version, eval_set, chosen))
                else None
            )
            for eval_set in SETS
        },
        "evaluation_set": evaluation_set_results(current.version, chosen),
        "earlier_rounds": earlier_rounds(round_id),
        "objectives_on_the_held_out_set": settings.objectives.model_dump(),
        "noise": settings.noise.model_dump(),
        "tolerance": settings.tolerance.model_dump(),
        "rule": RULE,
        "budget_left": round(left(found), 4),
        "models_allowed": {
            m.model: {
                "reasoning_efforts": m.reasoning_efforts,
                "price per million tokens": (
                    f"${m.input_price:.2f} in, ${m.output_price:.2f} out"
                ),
            }
            for m in models_of(found)
        },
    }
