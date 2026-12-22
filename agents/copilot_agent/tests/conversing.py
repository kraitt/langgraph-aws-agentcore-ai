"""Talking to the Copilot as a handler: the app records each turn and hands it on,
and the test has the Copilot take it, as its AgentCore app would."""

from typing import Any

from fastapi.testclient import TestClient

from agents.copilot_agent import turns
from agents.copilot_agent.tools import SignIn
from api.tests import tokens
from api.tests.tokens import bearer

DANA = tokens.token(tokens.EMAILS["HND-01"])
MARCUS = tokens.token(tokens.EMAILS["HND-02"])


def start(client: TestClient, message: str, token: str = DANA) -> tuple[str, str]:
    """Start a conversation with the app, and return its id and its first turn's."""
    reply = client.post(
        "/api/conversations", json={"message": message}, headers=bearer(token)
    )
    assert reply.status_code == 202, reply.text
    return reply.json()["conversation_id"], reply.json()["turn_id"]


def send(
    client: TestClient, conversation_id: str, message: str, token: str = DANA
) -> str:
    """Send a message in a conversation, and return its turn's id."""
    path = f"/api/conversations/{conversation_id}/messages"
    reply = client.post(path, json={"message": message}, headers=bearer(token))
    assert reply.status_code == 202, reply.text
    return reply.json()["turn_id"]


def answer(
    client: TestClient, conversation_id: str, given: str, token: str = DANA
) -> str:
    """Answer the confirmation a conversation waits on, and return the turn's id."""
    path = f"/api/conversations/{conversation_id}/confirmation"
    reply = client.post(path, json={"answer": given}, headers=bearer(token))
    assert reply.status_code == 202, reply.text
    return reply.json()["turn_id"]


def conversation(
    client: TestClient, conversation_id: str, token: str = DANA
) -> dict[str, Any]:
    path = f"/api/conversations/{conversation_id}"
    reply = client.get(path, headers=bearer(token))
    assert reply.status_code == 200, reply.text
    return reply.json()


def last_turn(
    client: TestClient, conversation_id: str, token: str = DANA
) -> dict[str, Any]:
    return conversation(client, conversation_id, token)["turns"][-1]


def ask(
    client: TestClient,
    message: str,
    llm: Any,
    token: str = DANA,
    conversation_id: str | None = None,
) -> SignIn:
    """Ask the Copilot something, in a new conversation or one given, and have it take
    the turn. Returns the turn's sign-in."""
    if conversation_id is None:
        conversation_id, turn_id = start(client, message, token)
    else:
        turn_id = send(client, conversation_id, message, token)
    signed = turns.check(token, conversation_id, turn_id)
    turns.take_turn(signed, message, llm)
    return signed


def leaves(found: Any) -> list[Any]:
    """Every string and bytes in nested containers."""
    if isinstance(found, (str, bytes)):
        return [found]
    if isinstance(found, dict):
        return [leaf for k, v in found.items() for leaf in leaves(k) + leaves(v)]
    if isinstance(found, (list, tuple, set)):
        return [leaf for each in found for leaf in leaves(each)]
    return []
