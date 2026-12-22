"""Every call from the backend to the Copilot. Each is one JSON payload that names an
operation and carries the handler's sign-in, posted to the Copilot's address with no
key or, with UNDERCOVER_COPILOT_RUNTIME set, sent to that runtime on AgentCore Runtime
in the conversation's own session.

A call that returns was taken. NotTaken means the Copilot has started nothing, and
Unknown that it may have. The payload holds the handler's sign-in, so nothing here
logs it.
"""

import json
import logging
import os
import time
from typing import Any

import boto3
import httpx
from botocore.exceptions import BotoCoreError, ClientError, HTTPClientError
from botocore.parsers import ResponseParserError

from api.agent_service import ONCE, NotTaken, Unknown, parsed

COPILOT_URL = "http://127.0.0.1:8081"
COPILOT_TIMEOUT = 10
# Runtime refuses a call while it starts or stops the session, before the call
# reaches the Copilot, so it's safe to try again.
CONFLICT = "RetryableConflictException"
WAITS = [1, 2, 3]
NOT_RUNNING = "The Copilot isn't running. Start it with npm run dev."
OUT_OF_REACH = "The Copilot on AgentCore Runtime is out of reach."
NO_ANSWER = (
    "The Copilot didn't answer in time. Reload the page to see whether it went through."
)
log = logging.getLogger("uvicorn.error")


def copilot() -> httpx.Client:
    """Return a client for the Copilot, at UNDERCOVER_COPILOT when it's set."""
    url = os.getenv("UNDERCOVER_COPILOT") or COPILOT_URL
    return httpx.Client(base_url=url, timeout=COPILOT_TIMEOUT)


def failed(reason: object) -> NotTaken:
    return NotTaken(502, f"The Copilot answered with an error: {reason}")


def on_laptop(payload: dict[str, Any]) -> bytes:
    """Post a payload to the Copilot at its address, which asks for no key."""
    try:
        with copilot() as client:
            response = client.post("/invocations", json=payload)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise NotTaken(503, NOT_RUNNING) from exc
    except httpx.HTTPError as exc:
        raise Unknown(NO_ANSWER) from exc
    if response.is_error:
        match parsed(response.content):
            case {"error": reason}:
                raise failed(reason)
        raise failed(response.text)
    return response.content


def invoke(runtime: str, session: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Send a payload to the conversation's session on Runtime, trying again while
    Runtime says the session is busy starting or stopping."""
    client = boto3.client("bedrock-agentcore", config=ONCE)
    request = {
        "agentRuntimeArn": runtime,
        "runtimeSessionId": session,
        "payload": json.dumps(payload),
    }
    for wait in WAITS:
        try:
            return client.invoke_agent_runtime(**request)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != CONFLICT:
                raise
        time.sleep(wait)
    return client.invoke_agent_runtime(**request)


def on_runtime(runtime: str, session: str, payload: dict[str, Any]) -> bytes:
    try:
        answer = invoke(runtime, session, payload)
    except ClientError as exc:
        raise failed(exc) from exc
    except (HTTPClientError, ResponseParserError) as exc:
        raise Unknown(NO_ANSWER) from exc
    except BotoCoreError as exc:  # Such as no connection, or no credentials.
        raise NotTaken(503, OUT_OF_REACH) from exc
    try:
        return answer["response"].read()
    except Exception as exc:  # Whatever cut the answer off, the request was sent.
        raise Unknown(NO_ANSWER) from exc


def send(operation: str, conversation_id: str, **inputs: str) -> None:
    """Send the Copilot an operation on a conversation, or raise NotTaken or Unknown,
    logging why with the operation and the conversation alone."""
    payload = {"operation": operation, "conversation_id": conversation_id, **inputs}
    runtime = os.getenv("UNDERCOVER_COPILOT_RUNTIME")
    try:
        said = (
            on_runtime(runtime, conversation_id, payload)
            if runtime
            else on_laptop(payload)
        )
        match parsed(said):
            case {"accepted": True}:
                return
            case {"refused": str(reason)}:
                raise NotTaken(409, reason)
        raise Unknown(NO_ANSWER)
    except (NotTaken, Unknown) as exc:
        log.warning(
            "Asking the Copilot for %s on conversation %s failed: %s",
            operation,
            conversation_id,
            exc.detail,
        )
        raise


def take_turn(conversation_id: str, turn_id: str, message: str, sign_in: str) -> None:
    """Ask the Copilot to take a turn on a handler's message, as that handler."""
    send(
        "take_turn",
        conversation_id,
        turn_id=turn_id,
        message=message,
        sign_in=sign_in,
    )


def answer_confirmation(
    conversation_id: str, turn_id: str, answer: str, sign_in: str
) -> None:
    """Ask the Copilot to carry a turn on with the handler's answer to its card."""
    send(
        "answer_confirmation",
        conversation_id,
        turn_id=turn_id,
        answer=answer,
        sign_in=sign_in,
    )
