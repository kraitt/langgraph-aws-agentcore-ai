"""Complete decision records, as claims manual section 14 asks for them, and the runs,
rounds and reviews that handlers start."""

from typing import Any

from api import configuration, going, improvement, main, store
from api.models import EvalSet

MAKER = "UnderCover Agent, version 1"


def calculated(claim_id: str, payout: float) -> None:
    """Put a calculation of the payout on file for the claim's current attempt."""
    worked_out = {"lines": [{"step": "Covered", "amount": payout}], "payout": payout}
    change_claim(claim_id, latest_calculation=worked_out)


def change_claim(claim_id: str, **values: Any) -> None:
    """Change a claim's record as it's kept; a value of None leaves the field out."""
    store.put("claims", {**store.found("claims", "Claim", claim_id=claim_id), **values})


def complete(decision: str, payout: float, **changes: Any) -> dict[str, Any]:
    """What record_decision takes."""
    return {
        "decision": decision,
        "payout": payout,
        "reason": "The flight was canceled and the costs are covered.",
        "section": "Section 3, Trip Delay",
        "decided_by": MAKER,
        **changes,
    }


def decide(client, claim_id: str, decision: str, payout: float, **changes: Any):
    """Record a decision, with a calculation that matches an approval's payout."""
    if decision == "approve":
        calculated(claim_id, round(payout, 2))
    body = complete(decision, payout, **changes)
    return client.post(f"/api/claims/{claim_id}/decision", json=body)


SETTINGS = {
    "version": 1,
    "model": "anthropic.claude-sonnet-4-6",
    "reasoning_effort": "medium",
}


# Runs, rounds and reviews as the app records them when a handler asks for them, but
# with ids of the test's own, without asking the agent, and any number at once.


def dispatch(run_id: str = "run-1", concurrency: int = 3) -> dict[str, Any]:
    writes = main.add_run(
        run_id,
        kind="dispatch",
        concurrency=concurrency,
        **configuration.run_settings(),
    )
    store.transact(*writes, going.naming(going.lock(), run_id=run_id))
    return main.get_run(run_id).model_dump()


def evaluation(
    run_id: str = "eval-1",
    eval_set: EvalSet = "held_out",
    tiny: bool = True,
    concurrency: int = 5,
    **changes: Any,
) -> dict[str, Any]:
    """A handler's evaluation, named in the lock, or a round's, named by its round."""
    settings = {**configuration.run_settings(), **changes}
    writes = main.add_evaluation(
        run_id, eval_set, tiny, concurrency=concurrency, **settings
    )
    if changes.get("round_id"):
        found = improvement.find_round(changes["round_id"])
        store.transact(*writes, improvement.with_run(found, run_id))
    else:
        store.transact(*writes, going.naming(going.lock(), run_id=run_id))
    return main.get_run(run_id).model_dump()


def open_round(round_id: str = "round-1", handler_id: str = "HND-01") -> None:
    writes = improvement.add_round(round_id, handler_id)
    store.transact(*writes, going.naming(going.lock(), round_id=round_id))


def review(
    round_id: str, decision: str, reason: str | None = None, handler_id: str = "HND-01"
) -> str:
    """Record a handler's review of the proposal waiting, and return its id."""
    handler = next(h for h in main.list_handlers() if h.handler_id == handler_id)
    found = improvement.check_open(round_id)
    proposal_id, write = improvement.record_review(found, handler, decision, reason)
    store.transact(write)
    return proposal_id
