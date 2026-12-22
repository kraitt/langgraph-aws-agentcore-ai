"""What the Copilot remembers of each handler, in an AgentCore Memory of its own: the
handler's message and the Copilot's answer from each turn, saved under the handler and
the conversation, which AgentCore turns into notes under /handlers/{handler}/. Nothing
else is saved: no tool calls, no tool results and never the sign-in."""

import logging

from langchain_core.messages import AIMessage, HumanMessage

from agents.copilot_agent import harness
from agents.copilot_agent.tools import SignIn

SETTING = "UNDERCOVER_COPILOT_MEMORY_ID"
NAME = "memory"
log = logging.getLogger(__name__)


def store() -> harness.BaseStore | None:
    """The Copilot's Memory, when its setting is there."""
    return harness.memory_store(SETTING)


def search(store: harness.BaseStore, handler_id: str, query: str) -> list[str]:
    """What the Copilot remembers about a handler that bears on their message."""
    try:
        found = store.search(("handlers", handler_id), query=query)
    except Exception as exc:
        raise harness.Refused(NAME, harness.error_text(exc)) from exc
    return [item.value["content"] for item in found]


def save(store: harness.BaseStore, signed: SignIn, message: str, answer: str) -> None:
    """Save a turn's message and answer under the handler and the conversation. A
    save that fails is only logged."""
    where = (signed.handler["handler_id"], signed.conversation_id)
    events = {
        f"{signed.turn_id}-message": HumanMessage(message),
        f"{signed.turn_id}-answer": AIMessage(answer),
    }
    try:
        for key, event in events.items():
            store.put(where, key, {"message": event})
    except Exception as exc:
        error = harness.error_text(exc)
        log.warning(
            "Conversation %s isn't in memory: %s", signed.conversation_id, error
        )
