"""Move the records of an install from before the prompts were in Amazon Bedrock: each
version's text to Bedrock, with the records naming it there and everything else as it
was. The deploy runs it as its last step."""

from typing import Any

from api import db, prompts, publishing, store
from api.improvement import OPEN, TEXTS
from api.store import Item

FROM = 18  # The last version of the records that held the text.
AT_ONCE = 100  # Writes in one of DynamoDB's transactions.
ROUNDS = ("version_before", "version_tried")  # The versions a round names.


def run() -> None:
    """Publish the text first, then change every record, the version of the records
    last, so running it again after a failure carries on."""
    rounds = store.scan("rounds")
    started = [found for found in rounds if found["status"] in OPEN]
    changed = [store.revised("rounds", without_text(found)) for found in rounds]
    for prompt, field in TEXTS.values():
        table = publishing.TABLES[prompt]
        found, after = publishing.records(prompt), prompts.outside(prompt)
        kept = moved(prompt, field, found, pinned(prompt, found, started))
        for record in found:
            rest = {name: value for name, value in record.items() if name != field}
            named = {**rest, **kept[prompts.digest(record[field])], "live_after": after}
            changed.append(store.write(table, named))
    for found in started:
        redraft(found)
    changed.append(
        store.write("schema_version", {"id": "undercover", "version": db.VERSION})
    )
    for start in range(0, len(changed), AT_ONCE):
        store.transact(*changed[start : start + AT_ONCE])


def pinned(prompt: prompts.Name, found: list[Item], started: list[Item]) -> set[int]:
    """The versions whose text must be kept: the current one, and an open round's."""
    if prompt == "recipe":
        return {found[-1]["version"], *(r["recipe_version"] for r in started)}
    current = [record["version"] for record in found if record["status"] == "kept"][-1]
    tried = {r[name] for r in started for name in ROUNDS if name in r}
    return {current, *tried}


def moved(
    prompt: prompts.Name, field: str, found: list[Item], first: set[int]
) -> dict[str, dict[str, Any]]:
    """What a record keeps of each text, by its digest. The texts needed come first and
    then the newest, as many as there's room for, published in their own order. A text
    there's no room for has no version in Bedrock."""
    ship = prompts.shipped(prompt)
    shipped = prompts.naming(ship.number, prompts.read(prompt, ship.number) or "")
    wanted = sorted(found, key=lambda r: (r["version"] in first, r["version"]))
    words = {prompts.digest(r[field]): r[field] for r in reversed(wanted)}
    kept = {each: {"prompt_digest": each} for each in words}
    kept[shipped["prompt_digest"]] = shipped
    new = [each for each in words if each != shipped["prompt_digest"]]
    room = new[: publishing.MOST - 1]
    order = [prompts.digest(record[field]) for record in found]
    for each in sorted(room, key=order.index):
        kept[each] = prompts.publish(prompt, words[each], each, lambda: None)
    return kept


def without_text(found: Item) -> Item:
    """A round whose proposals keep their text's digest in its place."""
    changed = {**found, "decisions": [named(each) for each in found["decisions"]]}
    if found.get("proposal"):
        changed["proposal"] = named(found["proposal"])
    return changed


def named(proposal: dict[str, Any]) -> dict[str, Any]:
    _, field = TEXTS[proposal["tool"]]
    args = dict(proposal["args"])
    if field not in args:
        return proposal
    return {**proposal, "prompt_digest": prompts.digest(args.pop(field)), "args": args}


def redraft(found: Item) -> None:
    """Make the text of a proposal waiting for a handler its prompt's draft."""
    proposal = found.get("proposal")
    if proposal and found["status"] == "waiting":
        prompt, field = TEXTS[proposal["tool"]]
        if words := proposal["args"].get(field):
            prompts.draft(prompt, words)
