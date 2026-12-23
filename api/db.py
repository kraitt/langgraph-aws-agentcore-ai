import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from api import prompts, store, tables

DATA = Path(__file__).parent.parent / "data"
CONTEXT = Path(__file__).parent.parent / "context"  # Read only while seeding.
INSTRUCTIONS = Path(__file__).parent / "instructions"
SEED_MODEL = {"model": "anthropic.claude-sonnet-4-6", "reasoning_effort": "medium"}
VERSION = 19  # Raise it whenever the tables change, so older records are caught.


def now() -> str:
    """The time now, as the records keep it."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def version() -> int:
    """The version of the records in DynamoDB, or 0 when there is none: no seed yet, or
    one that failed partway."""
    try:
        found = store.get("schema_version", id="undercover")
    except store.client().exceptions.ResourceNotFoundException:
        return 0
    return found["version"] if found else 0


def load(name: str) -> Any:
    """Read one JSON file from data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def load_context(name: str) -> Any:
    """Read one YAML file from context/."""
    return yaml.safe_load((CONTEXT / name).read_text(encoding="utf-8"))


def document(name: str) -> dict[str, Any]:
    """A document from context/ as a record, its version from its front matter."""
    text = (CONTEXT / f"{name}.md").read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2)
    version = yaml.safe_load(front)["version"]
    return {"name": name, "version": version, "text": body.strip()}


def in_file(name: str, key: str, *columns: str) -> list[dict[str, Any]]:
    """The records in one JSON file, each with its key, its columns and its data."""
    return [{key: r[key], **{c: r[c] for c in columns}, "data": r} for r in load(name)]


def queued(claim: dict[str, Any], position: int) -> dict[str, Any]:
    """A claim as a record, with its data as the customer sent it."""
    return {
        "claim_id": claim["claim_id"],
        "position": position,
        "customer_id": claim["customer_id"],
        "data": {k: v for k, v in claim.items() if k != "status"},
    }


def decisions(name: str, eval_set: str) -> list[dict[str, Any]]:
    return [
        {"claim_id": d["claim_id"], "eval_set": eval_set, "tiny": d["tiny"], "data": d}
        for d in load(f"evals/{name}")
    ]


def first_settings() -> dict[str, Any]:
    """The settings as seeded: the approval limit from the company's, and the rest
    from data/improvement.json."""
    limit = load("company.json")["payout_approval_limit"]
    return {"approval_limit": limit, **load("improvement.json")}


def first_changes(seeded_at: str) -> list[dict[str, Any]]:
    """The settings as seeded, each as a change that's later than any before it."""
    return [
        {
            "name": name,
            "change_id": store.number("settings"),
            "value": value,
            "changed_at": seeded_at,
        }
        for name, value in first_settings().items()
    ]


def shipped_text(prompt: prompts.Name) -> dict[str, Any]:
    """What the first record of a prompt keeps of the text the deploy published. Only
    what's published after the seed can go live in its place."""
    number = prompts.shipped(prompt).number
    words = prompts.read(prompt, number) or ""
    return {**prompts.naming(number, words), "live_after": prompts.outside(prompt)}


def first_version(seeded_at: str) -> dict[str, Any]:
    return {
        "version": 1,
        **shipped_text("claim"),
        **SEED_MODEL,
        "status": "kept",
        "created_at": seeded_at,
    }


def first_recipe(seeded_at: str) -> dict[str, Any]:
    return {
        "version": 1,
        **shipped_text("recipe"),
        "created_at": seeded_at,
    }


def seeded() -> dict[str, list[dict[str, Any]]]:
    """The records that come from data/ and context/ as they are, by table, as
    DynamoDB keeps them."""
    company_record = load("company.json")
    claim_records = load("claims.json") + load("security/claims.json")
    customers = in_file("customers.json", "customer_id", "name") + in_file(
        "security/customers.json", "customer_id", "name"
    )
    return {
        "company": [{"name": company_record["name"], "data": company_record}],
        "models": in_file("models.json", "model"),
        "payout_rules": [{"id": "current", "data": load_context("plans.yaml")}],
        "documents": [document("policy_wording"), document("claims_manual")],
        "handlers": in_file("handlers.json", "handler_id", "name", "email"),
        "policies": in_file("policies.json", "policy_id", "customer_id")
        + in_file("security/policies.json", "policy_id", "customer_id"),
        "customers": [{**c, "name_lower": c["name"].lower()} for c in customers],
        # Only the customers' claims are in the queue, never an evaluation's copies.
        "claims": [
            {
                **queued(c, i),
                "status": "waiting",
                "failures": 0,
                "sent_back": [],
                "queue": "queue",
                "revision": 0,
            }
            for i, c in enumerate(claim_records)
        ],
        "held_out_claims": [
            queued(c, i) for i, c in enumerate(load("evals/held_out_claims.json"))
        ],
        "handler_decisions": decisions("decisions.json", "evaluation")
        + decisions("held_out_decisions.json", "held_out"),
    }


def seed() -> int:
    """Create any missing tables, rebuild our records from data/ and context/, and
    return the number of claims."""
    store.create_missing()
    found = seeded()
    seed_store(found, now())
    return len(found["claims"])


def seed_store(found: dict[str, list[dict[str, Any]]], seeded_at: str) -> None:
    """Write the records into DynamoDB: empty ours but the checkpoints, write the
    records, and write the version last. DynamoDB has no transaction this large, so a
    seed that fails partway leaves no version, and the backend refuses to start until
    a seed succeeds. The prompts are read first, so a seed that can't reach them leaves
    the records as they were."""
    version, recipe = first_version(seeded_at), first_recipe(seeded_at)
    store.delete("schema_version", id="undercover")
    for table in tables.TABLES:
        if table.name != "checkpoints":
            store.empty(table.name)
    store.put_all("settings", first_changes(seeded_at))
    store.put_all("configurations", [version])
    store.put_all("recipes", [recipe])
    for name, items in found.items():
        store.put_all(name, items)
    store.put("work_lock", {"lock_id": 1, "revision": 0})
    store.put("schema_version", {"id": "undercover", "version": VERSION})
    prompts.forget_proposals()
