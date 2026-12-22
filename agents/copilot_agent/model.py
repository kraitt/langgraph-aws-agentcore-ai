"""The Copilot's model: Nova, behind the Copilot's guardrail."""

import os
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from agents.copilot_agent import harness

INSTRUCTIONS = Path(__file__).with_name("instructions.md")
GUARDRAIL_ID = "UNDERCOVER_COPILOT_GUARDRAIL_ID"
GUARDRAIL_VERSION = "UNDERCOVER_COPILOT_GUARDRAIL_VERSION"


def model() -> BaseChatModel:
    return harness.nova(guardrail())


def guardrail() -> harness.Guardrail | None:
    """The Copilot's guardrail, when its settings are there. An id with no version is
    an error, so half a setting never means an unguarded call."""
    guardrail_id = os.getenv(GUARDRAIL_ID)
    if not guardrail_id:
        return None
    return harness.Guardrail(guardrail_id, os.environ[GUARDRAIL_VERSION])


def instructions() -> str:
    return INSTRUCTIONS.read_text(encoding="utf-8")
