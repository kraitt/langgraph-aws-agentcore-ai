"""Putting part of our records back to where the seed started it, with nothing going.

The claims: the queue, with no dispatches, the first settings and no conversations with
the Copilot. The evaluations stay, with all that they name or are scored against: their
copies of claims, the rounds, the versions and recipes, and the handlers' decisions. So
do the counters, since a copy's id has its evaluation's number in it.

The evaluations: none, whoever or whatever started them, nor their copies of claims and
what's kept of those, and the next is evaluation 1. All else stays, the rounds and the
versions included.

Improvement: no rounds, and the first version and recipe, with the text the last deploy
published. All else stays: the claims queue, the dispatches, the evaluations handlers
ran themselves, the settings and the Copilot's conversations."""

from itertools import batched
from operator import itemgetter

from boto3.dynamodb.conditions import Attr
from fastapi import HTTPException

from api import db, going, prompts, store
from api.store import Item

MOST = 100  # Writes in one of DynamoDB's transactions.
# What's kept of a claim, by its id. The claims go last, since they lead to the rest.
OF_A_CLAIM = ("steps", "model_calls", "work_times", "grades", "claims")
OF_ITS_WORK = ("steps", "model_calls", "work_times")
COPILOTS = ("conversations", "turns", "copilot_steps")
# What the evaluations' claims are copies of, and what they're scored against.
OF_THE_SETS = ("held_out_claims", "handler_decisions")


def claims() -> int:
    """Start the claims queue over, unless something is going, and return the number of
    claims in it. What nothing needs any more goes after the queue is back, and a reset
    cut short there is finished by the next."""
    seeded = db.seeded()
    queue = seeded.pop("claims")
    work = store.retrying(lambda: start_queue_over(queue))
    for table, items in work.items():
        store.delete_all(table, items)
    for table, items in seeded.items():
        if table not in OF_THE_SETS:
            store.put_all(table, items)
    changes = store.scan("settings")
    store.put_all("settings", db.first_changes(db.now()))
    store.delete_all("settings", changes)
    for table in COPILOTS:
        store.empty(table)
    return len(queue)


def start_queue_over(queue: list[Item]) -> dict[str, list[Item]]:
    """Put the queue's claims back and delete the dispatches, in one transaction unless
    there are too many for that, and return what's kept of the work on those claims, to
    delete next. The lock leads, so a start that read the records as they were reads
    them again."""
    held = settled().lock
    old = store.scan("claims", Attr("evaluation_id").not_exists())
    ids = {claim["claim_id"] for claim in old}
    work = {
        table: [item for item in store.scan(table) if item["claim_id"] in ids]
        for table in OF_ITS_WORK
    }
    there = {claim["claim_id"] for claim in queue}
    dispatches = store.scan("runs", Attr("kind").eq("dispatch"))
    writes = [
        going.naming(held),
        *(store.write("claims", claim) for claim in queue),
        *(store.removal("claims", c) for c in old if c["claim_id"] not in there),
        *(store.removal("runs", run) for run in dispatches),
    ]
    for some in batched(writes, MOST):
        store.transact(*some)
    return work


def settled() -> going.Held:
    """The work lock and any round waiting for a handler, with nothing going. What went
    quiet is stopped first, as the next start would, since some of it stays."""
    held = going.hold()
    if held.stops:
        going.go(held)
        held = going.hold()
    return held


def evaluations() -> int:
    """Delete every evaluation, unless something is going or a round is open, and return
    how many there were. Their copies of claims go next, and the numbers start over
    last, since a copy's id has its evaluation's number in it. A reset cut short
    is finished by the next."""
    count = store.retrying(delete_evaluations)
    clear_copies()
    store.retrying(number_from_1)
    return count


def number_from_1() -> None:
    """Make the next evaluation number 1, unless one has started since the reset. The
    counter is read first, so one that starts meanwhile has this read it again."""
    found = store.get("counters", name="evaluations")
    if not store.scan("runs", Attr("kind").eq("evaluation")):
        store.transact(store.counted("evaluations", found, 0))


def delete_evaluations() -> int:
    """Delete the evaluations' runs, in one transaction unless there are too many for
    that. An open round has yet to compare its evaluations, so it keeps them all. The
    lock leads, so a start that read the records as they were reads them again."""
    held = settled()
    if held.round:
        number = held.round["number"]
        raise HTTPException(
            409, f"Round {number} is still open. Review its proposal or stop it first."
        )
    runs = store.scan("runs", Attr("kind").eq("evaluation"))
    writes = [
        going.naming(held.lock),
        *(store.removal("runs", run) for run in runs),
    ]
    for some in batched(writes, MOST):
        store.transact(*some)
    return len(runs)


def improvement() -> None:
    """Start improvement over, unless something is going. The prompts are read first, so
    a reset that can't reach them leaves the records as they were. What nothing names
    any more goes last, and a reset cut short there is finished by the next."""
    at = db.now()
    first = {"configurations": db.first_version(at), "recipes": db.first_recipe(at)}
    store.retrying(lambda: start_over(first))
    prompts.forget_proposals()
    clear_round_calls()
    clear_copies()


def start_over(first: dict[str, Item]) -> None:
    """Put back the first version and recipe, and delete those after them, the rounds
    and their evaluations, in one transaction unless there are too many for that. The
    lock leads, naming no round, so a start that read the records as they were reads
    them again."""
    held = going.hold()
    rounds = store.scan("rounds")
    runs = store.scan("runs", Attr("round_id").exists())
    writes = [
        store.revised("work_lock", {**held.lock, "round_id": None}),
        store.removal("counters", {"name": "rounds"}),
    ]
    for table, record in first.items():
        found = sorted(store.scan(table), key=itemgetter("version"), reverse=True)
        later = [item for item in found if item["version"] != record["version"]]
        writes.append(store.write(table, record))
        writes += [store.removal(table, item) for item in later]
    writes += [store.removal("rounds", item) for item in rounds]
    writes += [store.removal("runs", item) for item in runs]
    for some in batched(writes, MOST):
        store.transact(*some)


def clear_round_calls() -> None:
    """Delete the improver's calls in rounds that are gone."""
    calls = store.scan("improver_calls")
    there = {item["round_id"] for item in store.scan("rounds")}
    gone = [call for call in calls if call["round_id"] not in there]
    store.delete_all("improver_calls", gone)


def clear_copies() -> None:
    """Delete the copies of claims whose evaluation is gone, and what's kept of each.
    They're read before the runs, so an evaluation that starts meanwhile keeps its
    own."""
    copies = store.scan("claims", Attr("evaluation_id").exists())
    there = {run["run_id"] for run in store.scan("runs")}
    gone = {c["claim_id"] for c in copies if c["evaluation_id"] not in there}
    for table in OF_A_CLAIM if gone else ():
        found = [item for item in store.scan(table) if item["claim_id"] in gone]
        store.delete_all(table, found)
