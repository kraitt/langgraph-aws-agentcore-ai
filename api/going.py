"""One piece of the agent's work at a time: a dispatch, an evaluation, or a round of
improvement while the improver works on it. Resuming a claim isn't one, and goes beside
anything.

The work lock is one item that names the run and the round that went ahead last. A
start reads it and what it names by key, strongly consistent, never from an index, and
writes what it records with the lock in one transaction, which holds only if no one has
changed the lock since. So of two starts at once, the second reads again, and sees the
first.

The agent says each minute that its work is still going. Work the app hasn't heard about
for five minutes counts as stopped, once a handler next asks to start something.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from api import db, improvement, store
from api.agent_service import NotTaken
from api.store import Item

QUIET = timedelta(minutes=5)
WENT_QUIET = "The agent stopped answering"
RUNNING = {
    "dispatch": "A dispatch is already running. Try again once it finishes.",
    "evaluation": "An evaluation is already running. Try again once it finishes.",
}


def improving(number: int) -> str:
    return (
        f"The improver is working on round {number}."
        " Try again once it pauses or finishes."
    )


def quiet(heard_at: str) -> bool:
    """Whether it's five minutes since the app last heard about some work."""
    return datetime.now(UTC) - datetime.fromisoformat(heard_at) >= QUIET


def lock() -> Item:
    return store.found("work_lock", "Lock", lock_id=1)


def naming(held: Item, **names: str) -> Item:
    """The write of the lock read, naming the work that goes ahead, which holds only if
    no one has changed it since."""
    return store.revised("work_lock", {**held, **names})


@dataclass
class Held:
    """The lock as read, the round it names if that's still open, and the writes that
    stop what it names that went quiet."""

    lock: Item
    round: Item | None
    stops: list[Item] = field(default_factory=list)


def hold() -> Held:
    """Refuse a start while anything is going, and stop what has gone quiet."""
    held = Held(lock(), None)
    run = (
        store.get("runs", run_id=held.lock["run_id"]) if "run_id" in held.lock else None
    )
    if run and run["status"] == "running":
        if not quiet(run["heard_at"]):
            raise HTTPException(409, RUNNING[run["kind"]])
        held.stops.append(stopped(run, WENT_QUIET))
    found = (
        improvement.find_round(held.lock["round_id"])
        if "round_id" in held.lock
        else None
    )
    if found and found["status"] == "working":
        if not quiet(found["heard_at"]):
            raise HTTPException(409, improving(found["number"]))
        held.stops += stopping_round(found, WENT_QUIET)
    elif found and found["status"] in improvement.OPEN:
        held.round = found
    return held


def go(held: Held, *writes: Item, **names: str) -> None:
    """Write a start's records, the stops and the lock naming what goes ahead in one
    transaction, which holds only if no one has changed the lock since it was read."""
    store.transact(*held.stops, *writes, naming(held.lock, **names))


def stopped(run: Item, reason: str) -> Item:
    """The write that stops a running run, read with its revision, with the reason. A
    cancelled one says who cancelled it, however it ends."""
    because = run.get("cancelled_because", reason)
    return store.revised(
        "runs", {**run, "status": "stopped", "stopped_because": because}
    )


def stop_run(run_id: str, reason: str) -> None:
    """Stop a run, if it's still running, with the reason."""

    def stopping() -> None:
        run = store.found("runs", "Run", run_id=run_id)
        if run["status"] == "running":
            store.transact(stopped(run, reason))

    store.retrying(stopping)


def cancel_run(run_id: str, reason: str) -> None:
    """Cancel a running dispatch, with the reason; the first cancel stands. The dispatch
    is still running until the agent has let go of its claims and finishes it, so that
    no other starts on them too. One that has gone quiet is stopped at once."""

    def cancelling() -> None:
        run = store.found("runs", "Dispatch", run_id=run_id)
        if run["kind"] != "dispatch":
            raise HTTPException(404, f"Dispatch {run_id} not found")
        if run["status"] != "running":
            raise HTTPException(409, f"The dispatch has already {run['status']}.")
        cancelled = {"cancelled_because": reason, **run}
        store.transact(
            stopped(cancelled, reason)
            if quiet(run["heard_at"])
            else store.revised("runs", cancelled)
        )

    store.retrying(cancelling)


def shown(run: Item) -> Item:
    """A run as it's shown: one that was cancelled is cancelling while it's running, or
    stopped once it goes quiet, which the next start records."""
    if run["status"] != "running" or "cancelled_because" not in run:
        return run
    if quiet(run["heard_at"]):
        because = run["cancelled_because"]
        return {**run, "status": "stopped", "stopped_because": because}
    return {**run, "cancelling": True}


def stopping_round(
    found: Item, reason: str, stopped_by: str | None = None
) -> list[Item]:
    """The writes that stop an open round and its running evaluations, with the reason.
    A version it was trying, before its verdict, is rolled back."""
    changed, rolling_back = improvement.rolled_back(found, "the round was stopped")
    ended = {
        **changed,
        "status": "stopped",
        "stopped_because": reason,
        "stopped_by": stopped_by,
        "finished_at": db.now(),
    }
    running = [
        run for run in improvement.round_runs(found) if run["status"] == "running"
    ]
    return [
        store.revised("rounds", ended),
        *rolling_back,
        *(stopped(run, reason) for run in running),
    ]


def stop_round(round_id: str, reason: str) -> None:
    """Stop a round, if it's still open, and its running evaluation, with the reason."""

    def stopping() -> None:
        found = improvement.find_round(round_id)
        if found["status"] in improvement.OPEN:
            store.transact(*stopping_round(found, reason))

    store.retrying(stopping)


@contextmanager
def not_taken(undo: Callable[[str], None]) -> Iterator[None]:
    """Ask the agent to work what the app has recorded, and undo that, given the reason,
    when the agent didn't take it."""
    try:
        yield
    except NotTaken as exc:
        undo(str(exc.detail))
        raise
