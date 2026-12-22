"""Every call from the backend to the agent, the dashboard's only way to it. Each is
one JSON payload that names an operation, posted to the agent's address with the token
of the handler it's for or, with UNDERCOVER_AGENT_RUNTIME set, sent without it to that
runtime on AgentCore Runtime, where AWS checks who may call it. The token is never
logged.

A call that returns was taken. NotTaken means the agent has started nothing, and Unknown
that it may have.
"""

import json
import logging
import os
import uuid
from contextlib import suppress
from typing import Any

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, HTTPClientError
from botocore.parsers import ResponseParserError
from fastapi import HTTPException

AGENT_URL = "http://127.0.0.1:8080"
AGENT_TIMEOUT = 10
# One attempt, since a second could start the work twice, inside Lambda's 30 seconds.
ONCE = Config(
    retries={"total_max_attempts": 1},
    connect_timeout=5,
    read_timeout=20,
)
NOT_RUNNING = "The agent's service isn't running. Start it with npm run dev."
OUT_OF_REACH = "The agent on AgentCore Runtime is out of reach."
NO_ANSWER = (
    "The agent didn't answer in time. Reload the page to see whether it went through."
)
log = logging.getLogger("uvicorn.error")


class NotTaken(HTTPException):
    """The agent didn't take the work."""


class Unknown(HTTPException):
    """The agent may have taken the work, or may not."""

    def __init__(self, detail: str = NO_ANSWER) -> None:
        super().__init__(504, detail)


def agent() -> httpx.Client:
    """Return a client for the agent, at UNDERCOVER_AGENT when it's set."""
    url = os.getenv("UNDERCOVER_AGENT") or AGENT_URL
    return httpx.Client(base_url=url, timeout=AGENT_TIMEOUT)


def parsed(said: bytes) -> Any:
    """What the agent said, or None when it isn't JSON."""
    try:
        return json.loads(said)
    except ValueError:
        return None


def failed(reason: object) -> NotTaken:
    return NotTaken(502, f"The agent answered with an error: {reason}")


def on_laptop(payload: dict[str, Any], sign_in: str) -> bytes:
    """Post a payload to the agent at its address, and return what it said."""
    headers = {"Authorization": f"Bearer {sign_in}"}
    try:
        with agent() as client:
            response = client.post("/invocations", json=payload, headers=headers)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise NotTaken(503, NOT_RUNNING) from exc
    except httpx.HTTPError as exc:
        raise Unknown from exc
    if response.is_error:
        match parsed(response.content):
            case {"error": reason}:
                raise failed(reason)
        raise failed(response.text)
    return response.content


def on_runtime(runtime: str, payload: dict[str, Any]) -> bytes:
    """Send a payload to a new session on AgentCore Runtime, and return what it said."""
    try:
        answer = boto3.client("bedrock-agentcore", config=ONCE).invoke_agent_runtime(
            agentRuntimeArn=runtime,
            runtimeSessionId=str(uuid.uuid4()),
            payload=json.dumps(payload),
        )
    except ClientError as exc:
        raise failed(exc) from exc
    except (HTTPClientError, ResponseParserError) as exc:
        raise Unknown from exc
    except BotoCoreError as exc:  # Such as no connection, or no credentials.
        raise NotTaken(503, OUT_OF_REACH) from exc
    try:
        return answer["response"].read()
    except Exception as exc:  # Whatever cut the answer off, the request was sent.
        raise Unknown from exc


def send(payload: dict[str, Any], sign_in: str) -> None:
    """Send the agent a payload, or raise NotTaken or Unknown."""
    runtime = os.getenv("UNDERCOVER_AGENT_RUNTIME")
    said = on_runtime(runtime, payload) if runtime else on_laptop(payload, sign_in)
    match parsed(said):
        case {"accepted": True}:
            return
        case {"refused": str(reason)}:
            raise NotTaken(409, reason)
    raise Unknown


def ask(operation: str, sign_in: str, **inputs: object) -> None:
    """Ask the agent for an operation, logging why it wasn't taken or may not have
    been."""
    payload = {"operation": operation, **inputs}
    try:
        send(payload, sign_in)
    except (NotTaken, Unknown) as exc:
        why = exc.__cause__ or exc.detail
        log.warning("Asking the agent for %s failed: %s", payload, why)
        raise


def resume_claim(claim_id: str, sign_in: str) -> None:
    """Ask the agent to resume a claim after a handler's answer, which stands whatever
    becomes of the call."""
    with suppress(NotTaken, Unknown):
        ask("resume_claim", sign_in, claim_id=claim_id)


def work_run(run_id: str, sign_in: str) -> None:
    """Ask the agent to work a dispatch or an evaluation."""
    ask("work_run", sign_in, run_id=run_id)


def work_round(round_id: str, sign_in: str) -> None:
    """Ask the agent to work a round of improvement."""
    ask("work_round", sign_in, round_id=round_id)


def carry_round_on(round_id: str, proposal_id: str, sign_in: str) -> None:
    """Ask the agent to carry a round on after a handler's review of a proposal."""
    ask("carry_round_on", sign_in, round_id=round_id, proposal_id=proposal_id)
