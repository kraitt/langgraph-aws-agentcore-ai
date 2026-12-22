"""The improver, a sixth part of the agent: it works a round of improvement, as in
the Week 2 Day 5 lab. It runs the first evaluations the current version lacks, then
a supervised agent that follows its recipe with the lab's four tools. Each proposal
waits for a handler, and nothing it proposes takes effect until the backend has
recorded a handler's approval.

It reaches the backend only through agent.claims_agent.improver_api, and the claim
agents only through dispatcher.evaluate.
"""

import json
import uuid
from collections.abc import Mapping
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool

from agents.claims_agent import dispatcher, harness, improver_api

type EvalSet = Literal["evaluation", "held_out"]

IMPROVER: harness.ModelSettings = {
    "model": harness.NOVA,
    "reasoning_effort": harness.DEFAULT_EFFORT,
}
TIMEOUT = 300  # Seconds, as in the lab: writing a change takes longer than a claim.
MODEL_CALLS = 20
STEPS = 500  # Each model call is a few steps of the agent's graph, with middleware.
REQUEST = "Please carry out one round of your recipe."
FIRST: dict[EvalSet, int] = {"evaluation": 1, "held_out": 2}
EVALUATIONS: tuple[EvalSet, ...] = ("evaluation", "held_out", "held_out")
OPEN = ("working", "waiting")
Refused = improver_api.Refused


class Watch:
    """The round's watch on the improver's model calls: none once the round is
    stopped, and each reply's tokens and cost recorded with the round."""

    def __init__(self, round_id: str) -> None:
        self.round_id = round_id

    def may_call(self) -> bool:
        return improver_api.get_round(self.round_id)["status"] == "working"

    def used(self, usage: harness.Usage) -> None:
        improver_api.record_improver_call(self.round_id, dict(usage))


def allowed(models: list[dict[str, Any]], model: object, effort: object) -> bool:
    """Whether a model at a reasoning effort is among the models allowed."""
    return any(
        found["model"] == model and effort in found["reasoning_efforts"]
        for found in models
    )


def model() -> BaseChatModel:
    """The improver's model: Nova."""
    return harness.model(IMPROVER, timeout=TIMEOUT)


def evaluations(round_id: str, eval_sets: tuple[EvalSet, ...], version: int) -> bool:
    """Run whole-set evaluations of a version for a round, one after another, until
    the round is stopped. Whether they all ran."""
    concurrency = improver_api.get_round(round_id)["settings"]["round_concurrency"]
    for eval_set in eval_sets:
        try:
            run_id = str(uuid.uuid4())
            dispatcher.evaluate(run_id, eval_set, concurrency, version, round_id)
        except Exception:
            if is_open(round_id):
                raise
            return False
    return True


def verdict(round_id: str) -> str:
    """What the improver hears of the verdict, in the lab's words."""
    found = improver_api.decide_version(round_id)
    kept = found["verdict"] == "kept"
    current = found["version_tried"] if kept else found["version_before"]
    scores = {
        "held_out_before": found["scores_before"],
        "held_out_after": found["scores_after"],
    }
    return (
        f"{'Kept' if kept else 'Rolled back'} version {found['version_tried']}: "
        f"{found['why']}. Version {current} is now the current version.\n"
        f"{json.dumps(scores, indent=2)}"
    )


def evaluate_version(round_id: str) -> str:
    """Check the round can afford the three evaluations of its version, run them,
    and ask for the verdict."""
    try:
        check = improver_api.check_evaluations(round_id)
        if not check["allowed"]:
            return f"{check['message']}. The version is rolled back."
        tried = improver_api.get_round(round_id)["version_tried"]
        if not evaluations(round_id, EVALUATIONS, tried):
            return "The round was stopped during the evaluations."
        return verdict(round_id)
    except Refused as exc:
        return str(exc)


def tools(round_id: str, models: list[dict[str, Any]]) -> list[BaseTool]:
    """The lab's four tools, for one round."""

    @tool
    def read_results() -> str:
        """Read how the current version is doing: its scores on both sets, the evaluation claims it got wrong or explained least well beside the handlers' decisions, the earlier rounds, the objectives, the rule and what's left to spend."""  # noqa: E501
        return json.dumps(improver_api.read_results(round_id), indent=2)

    @tool(parse_docstring=True)
    def propose_change(
        instructions: str, model: str, reasoning_effort: str, reason: str
    ) -> str:
        """Propose a new version of the claim agent's configuration. A human reviews it before it's saved.

        Args:
            instructions: The claim agent's complete instructions
            model: One of the models allowed
            reasoning_effort: A reasoning level allowed for that model
            reason: Why this change should improve the scores
        """  # noqa: E501
        if not allowed(models, model, reasoning_effort):
            return (
                f"{model} at {reasoning_effort} isn't allowed. "
                "Choose from the models allowed."
            )
        change = {
            "instructions": instructions,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "reason": reason,
        }
        try:
            version = improver_api.create_version(round_id, change)
        except Refused as exc:
            return str(exc)
        return f"Saved as version {version['version']}. Run the evaluation next."

    @tool
    def run_evaluation() -> str:
        """Run the new version once on the evaluation set and twice on the held-out set, then keep it or roll it back."""  # noqa: E501
        return evaluate_version(round_id)

    @tool(parse_docstring=True)
    def propose_recipe(recipe: str, reason: str) -> str:
        """Propose a new version of your recipe for improving the claim agent. A human reviews it before it's saved.

        Args:
            recipe: The complete new recipe
            reason: What this round showed, and why the new recipe should lead to better changes
        """  # noqa: E501
        try:
            saved = improver_api.create_recipe(round_id, recipe, reason)
        except Refused as exc:
            return str(exc)
        return f"Saved as recipe version {saved['version']}."

    return [read_results, propose_change, run_evaluation, propose_recipe]


def build(found: Mapping[str, Any], llm: BaseChatModel | None = None) -> harness.Agent:
    """The improver for a round, from the round as the backend recorded it: its
    instructions around the round's recipe, and the models allowed when it started.
    A proposal to change to a model outside them runs, and the tool refuses it."""
    instructions = improver_api.get_instructions()
    recipe = improver_api.get_recipe(found["recipe_version"])
    models = found["models"]
    return harness.supervised_agent(
        llm or model(),
        tools(found["round_id"], models),
        f"{instructions}\n\n# Your recipe\n\n{recipe}\n",
        MODEL_CALLS,
        approvals={
            "propose_change": lambda args: allowed(
                models, args.get("model"), args.get("reasoning_effort")
            ),
            "propose_recipe": lambda args: True,
        },
        watch=Watch(found["round_id"]),
    )


def config(found: Mapping[str, Any]) -> harness.RunnableConfig:
    """The round's thread, with the improver's limit on steps."""
    return {**harness.config(found["round_id"]), "recursion_limit": STEPS}


def is_open(round_id: str) -> bool:
    return improver_api.get_round(round_id)["status"] in OPEN


def settle(
    round_id: str, agent: harness.Agent, settings: harness.RunnableConfig
) -> None:
    """After a stretch of the improver's work, record the proposal it waits on, or
    finish the round once it has ended. A stopped round is left as it is."""
    if improver_api.get_round(round_id)["status"] != "working":
        return
    waiting = harness.waiting_on(agent, settings)
    if waiting:
        request = waiting[0]["action_requests"][0]
        improver_api.record_proposal(round_id, request["name"], request["args"])
    else:
        improver_api.finish_round(round_id)


def why_not(round_id: str, proposal_id: str | None = None) -> str | None:
    """Why the improver can't work a round, or carry it on after a handler's review of
    a proposal, if it can't."""
    found = improver_api.get_round(round_id)
    if found["status"] not in OPEN:
        return f"Round {found['number']} is {found['status']}."
    if proposal_id and review_of(found, proposal_id) is None:
        return f"Round {found['number']} has no review of that proposal."
    return None


def review_of(found: Mapping[str, Any], proposal_id: str) -> dict[str, Any] | None:
    """A handler's review of a proposal, as the backend recorded it."""
    reviews = {review["proposal_id"]: review for review in found["decisions"]}
    return reviews.get(proposal_id)


def keep_going(round_id: str) -> None:
    """Tell the backend that the round's work is still going."""
    improver_api.hear_from_round(round_id)


def fail(round_id: str, reason: str) -> None:
    """Stop a round whose work failed, with the reason."""
    improver_api.fail_round(round_id, reason)


def first_evaluations(round_id: str) -> bool:
    """Run the evaluations the current version lacks: one on the evaluation set and
    two on the held-out set. Whether it has them all afterwards."""
    scores = improver_api.read_results(round_id)["scores"]
    lacking: tuple[EvalSet, ...] = tuple(
        eval_set
        for eval_set, wanted in FIRST.items()
        for _ in range(wanted - ((scores[eval_set] or {}).get("runs") or 0))
    )
    version = improver_api.get_round(round_id)["version_before"]
    if not evaluations(round_id, lacking, version):
        return False
    scores = improver_api.read_results(round_id)["scores"]
    return all(
        ((scores[eval_set] or {}).get("runs") or 0) >= wanted
        for eval_set, wanted in FIRST.items()
    )


def start(round_id: str, llm: BaseChatModel | None = None) -> None:
    """Work a round from its start: the first evaluations, then the improver until
    it pauses for a handler or ends. First evaluations cut short finish the round
    with no version tried."""
    complete = first_evaluations(round_id)
    found = improver_api.get_round(round_id)
    if found["status"] != "working":
        return
    if not complete:
        improver_api.finish_round(round_id)
        return
    agent, settings = build(found, llm), config(found)
    harness.ask(agent, REQUEST, settings)
    settle(round_id, agent, settings)


def carry_on(round_id: str, proposal_id: str, llm: BaseChatModel | None = None) -> None:
    """Resume the improver with a handler's review of a proposal, from the backend's
    record, until it pauses again or ends. It's built afresh from the round and its
    saved thread, so a round waiting for a handler survives a restart."""
    found = improver_api.get_round(round_id)
    agent, settings = build(found, llm), config(found)
    review = review_of(found, proposal_id) or {}
    answer = harness.answer(review["decision"], review["reason"])
    harness.resume(agent, answer, settings)
    settle(round_id, agent, settings)
