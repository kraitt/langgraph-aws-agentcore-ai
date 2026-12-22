"""Asking the agent for things through its AgentCore app, as the app does."""

import time
from typing import Any

from starlette.testclient import TestClient

from agents.claims_agent import entrypoint
from api.tests import tokens

ACCEPTED = (200, {"accepted": True})


def post(payload: Any, headers: dict[str, str]) -> tuple[int, Any]:
    """The status and the answer to a payload."""
    agent = TestClient(entrypoint.app)
    response = agent.post("/invocations", json=payload, headers=headers)
    return response.status_code, response.json()


def ask(operation: str, **inputs: Any) -> tuple[int, Any]:
    """The status and the answer to an operation, asked for with Dana's token."""
    return post({"operation": operation, **inputs}, tokens.DANA)


def refusal(reason: str) -> tuple[int, Any]:
    return 200, {"refused": reason}


def ping() -> str:
    return TestClient(entrypoint.app).get("/ping").json()["status"]


def until_done() -> None:
    """Wait for all the work the agent has going."""
    deadline = time.monotonic() + 60
    while ping() == "HealthyBusy":
        assert time.monotonic() < deadline
        time.sleep(0.01)
