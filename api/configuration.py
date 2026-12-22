"""The platform's settings, the models allowed, and the claim agent's configuration in
versions. A setting's value is its latest change, and the current version is the
newest one kept, so neither needs anything updated beside it. A version's instructions
are in Amazon Bedrock Prompt Management, and its record only names them."""

import difflib
from operator import itemgetter
from typing import Any

from boto3.dynamodb.conditions import Key
from fastapi import HTTPException

from api import judge, prompts, store
from api.models import (
    AllowedModel,
    Configuration,
    DiffKind,
    DiffLine,
    Handler,
    ModelChoice,
    Settings,
    SettingValues,
    Version,
    from_item,
)
from api.store import Item

CONTEXT_LINES = 3


def names() -> dict[str, str]:
    """Each handler's name, by id."""
    return {item["handler_id"]: item["name"] for item in store.scan("handlers")}


def changes() -> dict[str, Item]:
    """Each setting's latest change."""
    latest = {}
    for change in sorted(store.scan("settings"), key=itemgetter("change_id")):
        latest[change["name"]] = change
    return latest


def setting(name: str) -> Any:
    """One setting's value, from its latest change."""
    [latest] = store.query("settings", Key("name").eq(name), forward=False, limit=1)
    return latest["value"]


def current_settings() -> Settings:
    latest = changes()
    handlers = names()
    return Settings.model_validate(
        {
            "judge": judge.DEFAULT,
            **{name: change["value"] for name, change in latest.items()},
            "changes": {
                name: {
                    "changed_by": change.get("handler_id"),
                    "changed_by_name": handlers.get(change.get("handler_id", "")),
                    "changed_at": change["changed_at"],
                }
                for name, change in latest.items()
            },
        }
    )


def change_settings(values: SettingValues, handler: Handler, at: str) -> Settings:
    """Record a change, by the handler, for each setting whose value differs."""
    latest = changes()
    changed = [
        {
            "name": name,
            "change_id": store.number("settings"),
            "value": value,
            "handler_id": handler.handler_id,
            "changed_at": at,
        }
        for name, value in values.model_dump().items()
        if latest[name]["value"] != value
    ]
    if changed:
        store.transact(*(store.write("settings", change) for change in changed))
    return current_settings()


def current_judge() -> ModelChoice:
    """The judge of the evaluations that start now."""
    found = store.query("settings", Key("name").eq("judge"), forward=False, limit=1)
    return ModelChoice.model_validate(found[0]["value"]) if found else judge.DEFAULT


def choose_judge(choice: ModelChoice, handler: Handler, at: str) -> Settings:
    """Record the judge a handler chose, unless it's the judge already."""
    if choice != current_judge():
        change = {
            "name": "judge",
            "change_id": store.number("settings"),
            "value": choice.model_dump(),
            "handler_id": handler.handler_id,
            "changed_at": at,
        }
        store.transact(store.write("settings", change))
    return current_settings()


def allowed_models() -> list[AllowedModel]:
    """The models the claim agent and the judge may use."""
    found = sorted(store.scan("models"), key=lambda item: item["model"])
    return [AllowedModel.model_validate(item["data"]) for item in found]


def check_allowed(choice: ModelChoice) -> None:
    """Refuse a model that isn't allowed, or an effort it doesn't have."""
    efforts = {found.model: found.reasoning_efforts for found in allowed_models()}
    if choice.reasoning_effort not in efforts.get(choice.model, []):
        raise HTTPException(
            422,
            f"{choice.model} at {choice.reasoning_effort} isn't one of the models"
            " allowed.",
        )


def versions() -> list[Item]:
    """Every version, in order: a handful, read whole and strongly consistent."""
    return sorted(store.scan("configurations"), key=itemgetter("version"))


def current_record() -> Item:
    """The newest version kept whose text Bedrock still has."""
    for version in reversed(versions()):
        if version["status"] == "kept" and prompts.text("claim", version) is not None:
            return version
    raise HTTPException(503, "Amazon Bedrock has no text for any version kept.")


def with_text(version: Item) -> Configuration:
    """A version with its instructions, or a 410 when Bedrock no longer has them."""
    instructions = prompts.text("claim", version)
    if instructions is None:
        raise HTTPException(
            410, f"Amazon Bedrock no longer has version {version['version']}'s text."
        )
    return Configuration.model_validate({**version, "instructions": instructions})


def current_version() -> Configuration:
    return with_text(current_record())


def on_model(choice: ModelChoice, handler: Handler, at: str) -> Item | None:
    """The write of a new version, kept from the start: the current one's instructions
    on the model a handler chose. None if the current one is on it already."""
    current = current_record()
    chosen = choice.model_dump()
    if {name: current[name] for name in chosen} == chosen:
        return None
    version = {
        "version": versions()[-1]["version"] + 1,
        "prompt_version": current["prompt_version"],
        "prompt_digest": current["prompt_digest"],
        **chosen,
        "status": "kept",
        "proposed_from": current["version"],
        "reason": f"{handler.name} chose this model in the settings.",
        "approved_by": handler.handler_id,
        "approved_at": at,
        "created_at": at,
    }
    return store.write("configurations", version, store.new("version"))


def run_settings() -> dict[str, Any]:
    """What a run on the current version records: the version, and the model and effort
    its claim agents use."""
    current = current_record()
    return {name: current[name] for name in ["version", "model", "reasoning_effort"]}


def find_version(number: int) -> Item:
    return store.found("configurations", "Version", version=number)


def diff(old: str | None, new: str | None) -> list[DiffLine]:
    """The lines that change from one text to another, with a few around each change,
    as Python's difflib sees them. None when Bedrock no longer has one of them."""
    if old is None or new is None:
        return []
    kinds: dict[str, DiffKind] = {
        "@": "hunk",
        "+": "added",
        "-": "removed",
        " ": "context",
    }
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), lineterm="", n=CONTEXT_LINES
    )
    return [
        DiffLine(kind=kinds[line[0]], text=line if line[0] == "@" else line[1:])
        for line in lines
        if not line.startswith(("---", "+++"))
    ]


def list_versions() -> list[Version]:
    """Every version, newest first, each with its diff from the version it was
    proposed from."""
    found = versions()
    instructions = prompts.texts("claim", found)
    current = current_record()["version"]
    handlers = names()
    return [
        from_item(
            Version,
            {
                **item,
                "instructions": instructions[item["version"]],
                "approved_by_name": handlers.get(item.get("approved_by", "")),
                "current": item["version"] == current,
                "diff": diff(
                    instructions[item["proposed_from"]], instructions[item["version"]]
                )
                if "proposed_from" in item
                else [],
            },
        )
        for item in reversed(found)
    ]
