"""What goes between our records and the prompts in Bedrock: publishing a text a handler
has approved, recording a version published outside the app, and keeping within the ten
versions that Bedrock holds of a prompt."""

from operator import itemgetter
from typing import Any

from api import configuration, going, improvement, prompts, store
from api.db import now
from api.prompts import Published
from api.store import Item

TABLES: dict[prompts.Name, str] = {"claim": "configurations", "recipe": "recipes"}
# Two fewer than Bedrock holds, so a deploy and the Bedrock console have room for one
# each before the app next looks.
MOST = 8


def records(prompt: prompts.Name) -> list[Item]:
    """The records of a prompt's versions, in order."""
    return sorted(store.scan(TABLES[prompt]), key=itemgetter("version"))


def open_round(held: Item) -> Item | None:
    """The round the work lock names, if it's still open."""
    if "round_id" not in held:
        return None
    found = improvement.find_round(held["round_id"])
    return found if found["status"] in improvement.OPEN else None


def outside(there: list[Published], found: list[Item]) -> Published | None:
    """The newest version published outside the app, if it's still to be recorded. One
    from before the records began isn't."""
    newest = next((each for each in reversed(there) if not each.ours), None)
    if newest is None or newest.number in {r.get("prompt_version") for r in found}:
        return None
    began = max(record["live_after"] for record in found if "live_after" in record)
    return newest if newest.number > began else None


def adopt() -> None:
    """Record each prompt's newest version published outside the app, by a deploy or in
    the Bedrock console, which makes it the current one. While a round is open it
    waits, since the round compares its own version with the one it started from."""
    for prompt in prompts.PROMPTS:
        store.retrying(lambda prompt=prompt: adopting(prompt))


def adopting(prompt: prompts.Name) -> None:
    held, found = going.lock(), records(prompt)
    newest = outside(prompts.published(prompt), found)
    if newest is None or open_round(held):
        return
    words = prompts.read(prompt, newest.number)
    if words is None:
        return
    record: dict[str, Any] = {
        "version": found[-1]["version"] + 1,
        **prompts.naming(newest.number, words),
        "reason": f"Published in Amazon Bedrock, as its version {newest.number}.",
        "created_at": now(),
    }
    if prompt == "claim":
        current = configuration.run_settings()
        record |= {
            "model": current["model"],
            "reasoning_effort": current["reasoning_effort"],
            "status": "kept",
            "proposed_from": current["version"],
        }
    store.transact(
        store.write(TABLES[prompt], record, store.new("version")), going.naming(held)
    )
    make_room(prompt)


def publish(prompt: prompts.Name, words: str, proposal_id: str) -> dict[str, Any]:
    """Publish an approved proposal's text, and return what its record keeps of it."""
    return prompts.publish(prompt, words, proposal_id, lambda: make_room(prompt, 1))


def needed(prompt: prompts.Name) -> set[int]:
    """The versions of our own that are current, or that work going on uses."""
    held = going.lock()
    round_ = open_round(held) or {}
    if prompt == "recipe":
        return {improvement.latest_recipe(), round_.get("recipe_version", 0)}
    run = store.get("runs", run_id=held["run_id"]) if "run_id" in held else None
    return {
        configuration.current_record()["version"],
        run["version"] if run and run["status"] == "running" else 0,
        round_.get("version_before", 0),
        round_.get("version_tried", 0),
    }


def make_room(prompt: prompts.Name, more: int = 0) -> None:
    """Delete the texts least wanted until there's room for this many more: proposals
    that were never recorded, then versions rolled back, then the oldest. Never one
    that's needed, the shipped one, or one still to be recorded."""
    there = prompts.published(prompt)
    surplus = len(there) + more - MOST
    if surplus <= 0:
        return
    found, in_use = records(prompt), needed(prompt)
    waiting = outside(there, found)
    safe = {r.get("prompt_version") for r in found if r["version"] in in_use}
    safe |= {prompts.shipped(prompt).number, waiting.number if waiting else None}

    def wanted(version: Published) -> tuple[int, int]:
        uses = [r for r in found if r.get("prompt_version") == version.number]
        if not uses and version.ours:
            return 0, version.number
        rolled_back = all(r.get("status") == "rolled_back" for r in uses)
        return (1 if uses and rolled_back else 2), version.number

    spare = sorted((v for v in there if v.number not in safe), key=wanted)
    for version in spare[:surplus]:
        prompts.delete(prompt, version.number)
