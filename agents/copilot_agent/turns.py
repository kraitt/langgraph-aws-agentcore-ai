"""A turn of a conversation: from the handler's message, or their answer to the
confirmation, to the Copilot's answer or failure, each told to our app as the
handler."""

from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from agents.copilot_agent import api, graph, harness
from agents.copilot_agent.tools import SignIn

STOPPED_STEP = "This step was stopped before it finished."


class NoAnswer(Exception):
    """The Copilot ended a turn with nothing to say."""


def check(token: str, conversation_id: str, turn_id: str) -> SignIn:
    """The turn's sign-in, once our app has said whose it is, that the conversation is
    theirs and that the turn is working. Raises Refused otherwise, before any call to
    the model."""
    handler = api.get_me(token)
    conversation = api.get_conversation(token, conversation_id)
    found = [turn for turn in conversation["turns"] if turn["turn_id"] == turn_id]
    status = found[0]["status"] if found else "not found"
    if status != "working":
        raise harness.Refused(api.APP, f"Turn {turn_id} isn't working: it's {status}.")
    return SignIn(token, handler, conversation_id, turn_id)


def unanswered(messages: list[AnyMessage]) -> list[ToolMessage]:
    """An answer for each tool call the saved state left without one, as when a turn
    stopped partway through a step, since the model's API refuses such a call."""
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        ToolMessage(
            STOPPED_STEP, name=call["name"], tool_call_id=call["id"], status="error"
        )
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["id"] not in answered
    ]


def take_turn(signed: SignIn, message: str, llm: BaseChatModel | None = None) -> None:
    """Answer the handler's message, carrying the conversation on."""

    def given(copilot: graph.Copilot) -> dict[str, Any]:
        saved = copilot.get_state(graph.settings(signed.conversation_id)).values
        fixes = unanswered(saved.get("messages", []))
        return {
            "messages": [*fixes, HumanMessage(message)],
            "message": message,
            "model_calls": 0,
            "cost": 0.0,
        }

    work(signed, given, llm)


def work(
    signed: SignIn,
    given: Callable[[graph.Copilot], Any],
    llm: BaseChatModel | None,
) -> None:
    """Run the turn's graph and end the turn with its answer. A turn that fails is
    failed with our app, with what went wrong."""
    try:
        copilot = graph.build(signed.token, llm)
        go(copilot, given(copilot), signed)
    except Exception as exc:
        api.fail_turn(signed.token, signed.conversation_id, signed.turn_id, why(exc))
        raise


def answer_confirmation(
    signed: SignIn, answer: str, llm: BaseChatModel | None = None
) -> None:
    """Carry the turn on with the handler's answer to the confirmation card, from
    where the saved state stopped."""
    work(signed, lambda _: Command(resume=answer), llm)


def go(copilot: graph.Copilot, given: Any, signed: SignIn) -> None:
    """Run the graph to its answer, or to a pause, which our app then shows as a card.
    A pause our app refuses goes back to the model with the reason."""
    while True:
        graph.run(copilot, given, signed)
        waiting = copilot.get_state(graph.settings(signed.conversation_id)).interrupts
        if not waiting:
            end(copilot, signed)
            return
        claim_id = waiting[0].value["claim_id"]
        try:
            api.pause_turn(
                signed.token, signed.conversation_id, signed.turn_id, claim_id
            )
        except harness.Refused as refused:
            given = Command(resume={"refused": refused.reason})
        else:
            return


def end(copilot: graph.Copilot, signed: SignIn) -> None:
    values = copilot.get_state(graph.settings(signed.conversation_id)).values
    last = values["messages"][-1]
    answer = last.text if isinstance(last, AIMessage) else ""
    if not answer:
        raise NoAnswer("The Copilot finished without an answer")
    ended = {
        "answer": answer,
        "model_calls": values["model_calls"],
        "cost": values["cost"],
    }
    api.end_turn(signed.token, signed.conversation_id, signed.turn_id, ended)


def why(exc: Exception) -> str:
    """What went wrong, in a line for the sidebar."""
    if isinstance(exc, (graph.TooManyCalls, NoAnswer)):
        return str(exc)
    if isinstance(exc, harness.Refused):
        return f"Refused by {exc.by}: {exc.reason}"
    return harness.error_text(exc)
