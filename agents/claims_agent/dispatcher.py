"""The dispatcher: a LangGraph graph with no model, in the shape of the lab's. It lists
the claims to work, sends each to a claim agent, up to N at once, and finishes the
run: a dispatch on the queue, or an evaluation on copies of a set's claims, each judged
once it's decided, beside the work on the others. Each claim keeps its own thread and
saves its own progress, so the dispatcher saves nothing: the next dispatch finishes what
a stopped one left. No dispatch works an evaluation's copies, so before it finishes, an
evaluation carries on itself with those that the model's limits left in progress.

It reaches the backend only through api.py, and the claim agent only through
claim_agent.work_claim.
"""

import contextvars
import operator
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import sleep
from typing import Annotated, Any, TypedDict

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.runnables import RunnableConfig
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy, Send

from agents.claims_agent import api, claim_agent, harness

WAITED_ON = (ModelRateLimitError, ModelTimeoutError)
RETRY = RetryPolicy(initial_interval=10.0, max_attempts=3, retry_on=WAITED_ON)
# Seconds an evaluation waits after each claim in a row that the model's limits still
# stop with no other claim being worked. Bedrock's quotas are by the minute.
WAITS = (15.0, 30.0, 60.0)
JUDGED_AT_ONCE = 5  # So Bedrock isn't sent 25 at once.


class Dispatch(TypedDict):
    """What the dispatcher keeps for one run."""

    run_id: str
    claims: list[str]
    results: Annotated[list[str], operator.add]


class Task(TypedDict):
    """One claim for a worker, in its run."""

    claim_id: str
    run_id: str


@dataclass
class Judging:
    """What one run's nodes share: the threads that have its claims judged, so no claim
    agent waits for the judge."""

    threads: ThreadPoolExecutor


def partway(claim: dict[str, Any]) -> bool:
    """In progress, or approved and not yet paid."""
    if claim["status"] == "in_progress":
        return True
    approved = claim["decision"] == "approve" and claim["status"] == "decided"
    return approved and claim["paid_amount"] is None


def oldest_first(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Oldest submitted first; the sort keeps queue order for claims on one day."""
    return sorted(claims, key=lambda claim: claim["submitted_on"])


def list_claims(state: Dispatch) -> dict[str, Any]:
    """The claims to work. An evaluation's are its copies, recorded on its run. A
    dispatch's are every claim left partway, then every waiting or sent-back claim,
    each oldest submitted first, leaving out any that a resume holds, and they are
    recorded on the run in that order."""
    run = api.get_run(state["run_id"])
    if run["kind"] == "evaluation":
        return {"claims": [claim["claim_id"] for claim in run["claims"]]}
    queue = [c for c in api.list_claims() if not c["held"]]
    first = [c for c in queue if partway(c)]
    waiting = [c for c in queue if c["status"] in {"waiting", "sent_back"}]
    ordered = [*oldest_first(first), *oldest_first(waiting)]
    claim_ids = [claim["claim_id"] for claim in ordered]
    api.set_run_claims(state["run_id"], claim_ids)
    return {"claims": claim_ids}


def fan_out(state: Dispatch) -> list[Send] | str:
    """Send each claim to a claim agent, or go straight to the finish with none."""
    sends = [
        Send("work_claim", Task(claim_id=claim_id, run_id=state["run_id"]))
        for claim_id in state["claims"]
    ]
    return sends or "finish"


def work_claim(state: Task) -> dict[str, Any]:
    """Work one claim, and once more, afresh, if it went back to the queue and its run
    isn't stopped or cancelled. A claim starts only while its run may start more."""
    if not api.get_run(state["run_id"])["may_start"]:
        line = f"{state['claim_id']}  not started: the run is stopped or spent"
        print(line, flush=True)
        return {"results": [line]}
    # A resume may have taken the claim since it was listed.
    if api.get_claim(state["claim_id"])["held"]:
        line = f"{state['claim_id']}  not worked: its resume is already working it"
        print(line, flush=True)
        return {"results": [line]}
    lines = []
    for _ in range(2):
        lines.append(claim_agent.work_claim(state["claim_id"], state["run_id"]))
        print(lines[-1], flush=True)
        if api.get_claim(state["claim_id"])["status"] != "waiting":
            break
        if not api.still_going(state["run_id"]):
            break
    return {"results": lines}


def judge_claim(claim_id: str) -> None:
    """Have a claim judged. One that can't be now is left for the finish, which has any
    that are left judged."""
    try:
        api.judge_claim(claim_id)
    except Exception as exc:
        print(f"{claim_id}  not judged yet: {type(exc).__name__}: {exc}", flush=True)


def work_and_judge(state: Task, runtime: Runtime[Judging]) -> dict[str, Any]:
    """Work one claim, and have an evaluation's judged once it's decided, which the
    next claim doesn't wait for."""
    worked = work_claim(state)
    claim = api.get_claim(state["claim_id"])
    if claim["evaluation_id"] and claim["decision"]:
        runtime.context.threads.submit(judge_claim, state["claim_id"])
    return worked


def left_in_progress(claim_id: str, error: BaseException) -> str:
    """The line of a claim that the model's limits left in progress."""
    line = f"{claim_id}  still in progress: {type(error).__name__}: {error}"
    print(line, flush=True)
    return line


def still_in_progress(state: Task, error: NodeError) -> Command:
    """Once the retries run out, leave the claim in progress, for the next dispatch or
    for its evaluation to carry on with. Any other error, such as the backend out of
    reach, stops the dispatch."""
    if not isinstance(error.error, WAITED_ON):
        raise error.error
    line = left_in_progress(state["claim_id"], error.error)
    return Command(update={"results": [line]}, goto="carry_on")


def carry_on(state: Dispatch, runtime: Runtime[Judging]) -> dict[str, Any]:
    """Carry on with an evaluation's claims left in progress, one at a time, which asks
    the least of the model's quota. After one that's still stopped, wait and go on to
    the next, until waiting no longer helps. A dispatch leaves its own for the next."""
    run_id = state["run_id"]
    run = api.get_run(run_id)
    if run["kind"] != "evaluation":
        return {}
    left = deque(c["claim_id"] for c in run["claims"] if c["status"] == "in_progress")
    lines: list[str] = []
    waits = iter(WAITS)
    while left and api.still_going(run_id):
        claim_id = left.popleft()
        try:
            worked = work_and_judge(Task(claim_id=claim_id, run_id=run_id), runtime)
        except WAITED_ON as exc:
            lines.append(left_in_progress(claim_id, exc))
            left.append(claim_id)
            wait = next(waits, None)
            if wait is None:
                break
            sleep(wait)
        else:
            lines += worked["results"]
            waits = iter(WAITS)
    return {"results": lines}


def finish(state: Dispatch, runtime: Runtime[Judging]) -> dict[str, Any]:
    """Finish the run once every claim sent to be judged has been; the backend has any
    others judged, and builds its summary from its records."""
    runtime.context.threads.shutdown()
    api.finish_run(state["run_id"])
    return {}


def build(retry: RetryPolicy) -> CompiledStateGraph[Any, Any, Any, Any]:
    """The dispatcher's graph, with the retry policy for its workers."""
    builder = StateGraph(Dispatch, context_schema=Judging)
    builder.add_node("list_claims", list_claims)
    # LangGraph's types leave out the NodeError an error handler is given.
    handler: Any = still_in_progress
    builder.add_node(
        "work_claim",
        work_and_judge,
        input_schema=Task,
        retry_policy=retry,
        error_handler=handler,
    )
    builder.add_node("carry_on", carry_on)
    builder.add_node("finish", finish)
    builder.add_edge(START, "list_claims")
    builder.add_conditional_edges("list_claims", fan_out, ["work_claim", "finish"])
    builder.add_edge("work_claim", "carry_on")
    builder.add_edge("carry_on", "finish")
    builder.add_edge("finish", END)
    return builder.compile()


dispatcher = build(RETRY)


def evaluate(
    run_id: str, eval_set: api.EvalSet, concurrency: int, version: int, round_id: str
) -> list[str]:
    """Create a round's evaluation of a version through the backend, with copies of all
    its set's claims, and work it. Returns each claim's line."""
    settings = {
        "version": version,
        **harness.model_settings(api.get_version(version)),
        "round_id": round_id,
    }
    api.create_evaluation(run_id, eval_set, False, concurrency, settings)
    return work(run_id)


def work(run_id: str) -> list[str]:
    """Work a run's claims with the dispatcher's graph, with up to the run's N claim
    agents at once. Returns each claim's line. The graph runs in a fresh context, as
    the harness runs each claim's, since a graph compiled without a saver otherwise
    saves into the thread of the graph that called it, such as the improver's."""
    state = {"run_id": run_id, "results": []}
    settings: RunnableConfig = {"max_concurrency": api.get_run(run_id)["concurrency"]}
    judging = Judging(ThreadPoolExecutor(JUDGED_AT_ONCE))
    try:
        result = contextvars.Context().run(
            lambda: dispatcher.invoke(state, settings, context=judging)
        )
    finally:
        # Work that failed leaves no more claims to judge.
        judging.threads.shutdown(wait=False, cancel_futures=True)
    return result["results"]
