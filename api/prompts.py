"""The text of the claim agent's instructions and of the improver's recipe, in Amazon
Bedrock Prompt Management, the only place it's kept. The deploy makes both prompts, from
the files in cdk/prompts/.

Our records name a text by the number of its version in Bedrock and by its digest, which
tells whether the text there is still the one recorded. A prompt's draft is the text of
a proposal waiting for a handler, and never goes live as it is."""

import hashlib
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache, lru_cache
from typing import Any, Literal

from boto3.session import Session
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import HTTPException

type Name = Literal["claim", "recipe"]

PROMPTS: tuple[Name, ...] = ("claim", "recipe")
DRAFT = "DRAFT"
VARIANT = "text"  # As in cdk/stacks/prompts.py, like the two below.
TITLE = "undercover-{}"
SHIPPED = "Shipped with UnderCover"
# How the description of a version the app published begins. Any other version was
# published outside the app: by a deploy, or by someone in the Bedrock console.
PROPOSAL = "Proposal"
# Bedrock takes two changes a second to a prompt, and ten reads.
RETRIED = Config(retries={"total_max_attempts": 8, "mode": "standard"})


@dataclass(frozen=True)
class Published:
    """A version of a prompt, as Bedrock lists it, without its text."""

    number: int
    note: str

    @property
    def ours(self) -> bool:
        return self.note.startswith(PROPOSAL)


@cache
def client() -> Any:
    """The process's one client, in the AWS CLI's account and region."""
    return Session().client("bedrock-agent", config=RETRIED)


@cache
def identifier(prompt: Name) -> str:
    """The prompt's ARN, which the deploy gives the functions, or on a laptop its id,
    found by its name."""
    if given := os.getenv(f"UNDERCOVER_{prompt.upper()}_PROMPT"):
        return given
    title = TITLE.format(prompt)
    for found in listed():
        if found["name"] == title:
            return found["id"]
    raise RuntimeError(
        f"There is no prompt {title} in Amazon Bedrock in {client().meta.region_name}."
        " Run `cdk deploy` to make it."
    )


def listed(**request: str) -> Iterable[dict[str, Any]]:
    for page in client().get_paginator("list_prompts").paginate(**request):
        yield from page["promptSummaries"]


def digest(text: str) -> str:
    """A text's hash, whatever its white space."""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def published(prompt: Name) -> list[Published]:
    """The versions Bedrock has of a prompt, in order, without the draft."""
    found = [
        Published(int(each["version"]), each.get("description", ""))
        for each in listed(promptIdentifier=identifier(prompt))
        if each["version"] != DRAFT
    ]
    return sorted(found, key=lambda version: version.number)


def shipped(prompt: Name) -> Published:
    """The version the latest deploy published."""
    found = [each for each in published(prompt) if each.note.startswith(SHIPPED)]
    if not found:
        raise RuntimeError(
            f"{TITLE.format(prompt)} has no version from a deploy in Amazon Bedrock."
            " Run `cdk deploy` to publish one."
        )
    return found[-1]


def outside(prompt: Name) -> int:
    """The number of the newest version published outside the app."""
    return max((v.number for v in published(prompt) if not v.ours), default=0)


def read(prompt: Name, number: int | None = None) -> str | None:
    """The text of a version as Bedrock has it now, or of the draft; None when it has no
    such version."""
    version = {"promptVersion": str(number)} if number else {}
    try:
        found = client().get_prompt(promptIdentifier=identifier(prompt), **version)
    except client().exceptions.ResourceNotFoundException:
        return None
    [variant] = found["variants"]
    return variant["templateConfiguration"]["text"]["text"]


class Gone(Exception):
    """Bedrock no longer has the text that was recorded."""


@lru_cache(maxsize=64)
def unchanging(prompt: Name, number: int, recorded: str) -> str:
    """A version's text, read once, since Bedrock never changes a version's."""
    found = read(prompt, number)
    if found is None or digest(found) != recorded:
        raise Gone
    return found


def text(prompt: Name, record: dict[str, Any]) -> str | None:
    """The text a record names, or None when Bedrock no longer has it."""
    number = record.get("prompt_version")
    if number is None:
        return None
    try:
        return unchanging(prompt, number, record["prompt_digest"])
    except Gone:
        return None


def texts(prompt: Name, records: list[dict[str, Any]]) -> dict[int, str | None]:
    """The text each record names, by the record's version, asking Bedrock only for
    those it has."""
    there = {each.number for each in published(prompt)}
    return {
        record["version"]: text(prompt, record)
        if record.get("prompt_version") in there
        else None
        for record in records
    }


def naming(number: int, words: str) -> dict[str, Any]:
    """What a record keeps of a text."""
    return {"prompt_version": number, "prompt_digest": digest(words)}


def draft(prompt: Name, words: str) -> None:
    """Make a text the prompt's draft, in place of the last."""
    if not words.strip():
        raise HTTPException(422, "The proposal has no text.")
    variant = {
        "name": VARIANT,
        "templateType": "TEXT",
        "templateConfiguration": {"text": {"text": words}},
    }
    try:
        client().update_prompt(
            promptIdentifier=identifier(prompt),
            name=TITLE.format(prompt),
            defaultVariant=VARIANT,
            variants=[variant],
        )
    except client().exceptions.ValidationException as exc:
        why = exc.response["Error"]["Message"]
        raise HTTPException(422, f"Amazon Bedrock refused the text: {why}") from None


def publish(
    prompt: Name, words: str, name: str, make_room: Callable[[], None]
) -> dict[str, Any]:
    """Publish a text as the prompt's next version, under a name of its own, and return
    what a record keeps of it. Publishing the same name again finds the version it has,
    so a request tried again publishes nothing twice."""
    note = f"{PROPOSAL} {name}"
    for each in published(prompt):
        if each.note == note:
            return naming(each.number, words)
    make_room()
    draft(prompt, words)
    made = client().create_prompt_version(
        promptIdentifier=identifier(prompt), description=note
    )
    return naming(int(made["version"]), words)


def delete(prompt: Name, number: int) -> None:
    """Delete one version, never the prompt."""
    try:
        client().delete_prompt(
            promptIdentifier=identifier(prompt), promptVersion=str(number)
        )
    except client().exceptions.ResourceNotFoundException:
        pass


def forget_proposals() -> None:
    """Delete every version the app published, which no record names after a reset. Any
    that Bedrock doesn't delete now go first when it next needs room."""
    for prompt in PROMPTS:
        for each in published(prompt):
            if each.ours:
                try:
                    delete(prompt, each.number)
                except ClientError as exc:
                    print(f"Left version {each.number} of {prompt}: {exc}")
