"""The Copilot's graph, written by hand in the shape of the claim agent's: the agent
node calls the model, the tools node is LangGraph's ToolNode, and the loop runs between
them until the model answers. The tools node records each tool call with our app as a
card, as it starts and as it ends. Each conversation is a thread, saved after every
step. With the Copilot's Memory, a turn starts by recalling what it remembers about the
handler and ends by remembering the handler's message and its answer.

The handler's sign-in is in the graph's context, which LangGraph never saves, and never
in its state or its config.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypedDict, cast

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from agents.copilot_agent import api, harness, mcp_client, memory, model, tools
from agents.copilot_agent.tools import SignIn

MODEL_CALL_LIMIT = 25
GRAPH_STEPS = 100  # Each model call is two steps of the graph.
CARD_TEXT = 4000  # The most of what was asked or came back that a card keeps.
WITHHELD = "[The handler's message was blocked, so it isn't here.]"

type Copilot = CompiledStateGraph[Any, Any, Any, Any]
type Executed = ToolMessage | Command[Any]


class State(TypedDict):
    """What the Copilot keeps of a conversation, saved after every step: the messages,
    and the current turn's message, what it remembered for it, and its model calls
    and their cost."""

    messages: Annotated[list[AnyMessage], add_messages]
    message: str
    remembered: list[str]
    model_calls: int
    cost: float


class TooManyCalls(Exception):
    """The Copilot made as many model calls in a turn as it may, with no answer."""


def prompt(instructions: str, handler: dict[str, Any], remembered: list[str]) -> str:
    """The instructions, with who the Copilot works for, what they may do and what it
    remembers about them."""
    able = "can" if handler["can_approve_over_limit"] else "can't"
    today = datetime.now(UTC).date().isoformat()
    written = f"""{instructions}

# Who you work for

You work for {handler["name"]} ({handler["handler_id"]}), {handler["role"]}. They {able} sign off payouts over the approval limit. Today is {today}."""  # noqa: E501 - the model's words
    if not remembered:
        return written
    notes = "\n".join(f"- {note}" for note in remembered)
    return f"{written}\n\n# What you remember about them\n\n{notes}"


@dataclass
class Nodes:
    llm: Runnable[LanguageModelInput, AIMessage]
    instructions: str

    def agent(self, state: State, runtime: Runtime[SignIn]) -> dict[str, Any]:
        calls = state["model_calls"] + 1
        if calls > MODEL_CALL_LIMIT:
            raise TooManyCalls(
                f"The Copilot made {MODEL_CALL_LIMIT} model calls without an answer"
            )
        written = prompt(
            self.instructions, runtime.context.handler, state["remembered"]
        )
        reply = self.llm.invoke([SystemMessage(written), *state["messages"]])
        cost = state["cost"] + harness.cost(reply)
        messages = blocked(state, reply) if harness.blocked(reply) else [reply]
        return {"messages": messages, "model_calls": calls, "cost": cost}


def blocked(state: State, reply: AIMessage) -> list[AnyMessage]:
    """What a turn the guardrail blocked leaves in the conversation: its words alone,
    with no tool call, and nothing of the handler's message, saved over under its own
    id. The guardrail checks only the newest message, so the model would read it
    unchecked on the next turn."""
    asked = next(
        message
        for message in reversed(state["messages"])
        if isinstance(message, HumanMessage) and message.text == state["message"]
    )
    return [
        asked.model_copy(update={"content": WITHHELD}),
        reply.model_copy(update={"content": reply.text, "tool_calls": []}),
    ]


def recall(state: State, runtime: Runtime[SignIn]) -> dict[str, Any]:
    """Look up what the Copilot remembers about the handler that bears on their
    message, as a card. A search that fails is a refused card, and the turn goes on."""
    if runtime.store is None:
        return {"remembered": []}
    signed = runtime.context
    handler_id = signed.handler["handler_id"]
    step_id = open_card(signed, "search_memory", {"query": state["message"]})
    try:
        found = memory.search(runtime.store, handler_id, state["message"])
    except harness.Refused as refused:
        close_card(signed, step_id, "refused", "", refused.reason)
        return {"remembered": []}
    said = "\n".join(found) or f"Nothing remembered yet under /handlers/{handler_id}/"
    close_card(signed, step_id, "done", said, None)
    return {"remembered": found}


def remember(state: State, runtime: Runtime[SignIn]) -> dict[str, Any]:
    """Save the handler's message and the answer to the handler's memory, unless the
    guardrail blocked either."""
    last = state["messages"][-1]
    if runtime.store is not None and last.text and not harness.blocked(last):
        memory.save(runtime.store, runtime.context, state["message"], last.text)
    return {}


def after_agent(state: State) -> str:
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else "remember"


def to_confirm(messages: list[AnyMessage]) -> str | None:
    """The claim the latest tool calls asked the handler to confirm a sign-off of."""
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            return None
        if message.status != "error" and isinstance(message.artifact, dict):
            return message.artifact.get("confirm")
    return None


def after_tools(state: State) -> str:
    return "confirm" if to_confirm(state["messages"]) else "agent"


def confirm(state: State) -> Command[Literal["sign_off", "agent"]]:
    """Wait for the handler to answer the confirmation card, with nothing before the
    interrupt, since a resume runs this node again from the top. Our app builds the
    card from its own records."""
    claim_id = to_confirm(state["messages"])
    answer = interrupt({"claim_id": claim_id})
    if answer == "sign_off":
        return Command(goto="sign_off")
    if answer == "cancel":
        told = (
            f"The handler pressed Cancel on the confirmation card, so {claim_id} is"
            " not signed off and nothing was paid. Tell them you haven't signed it"
            " off, and ask what they'd like to do instead."
        )
    else:
        told = (
            f"Our app wouldn't show the confirmation card for {claim_id}:"
            f" {answer['refused']} Nothing was signed off or paid. Tell the handler."
        )
    return Command(goto="agent", update={"messages": [HumanMessage(told)]})


def sign_off(state: State, runtime: Runtime[SignIn]) -> dict[str, Any]:
    """Sign the claim off as the handler, once they've confirmed, as a card of its
    own, and tell the model what happened. A node of its own, so a resume never
    repeats it."""
    signed = runtime.context
    claim_id = to_confirm(state["messages"]) or ""
    step_id = open_card(signed, "sign_off_claim", {"claim_id": claim_id})
    try:
        claim = api.sign_off_claim(signed.token, claim_id)
    except harness.Refused as refused:
        close_card(signed, step_id, "refused", "", refused.reason)
        told = f"Our app refused the sign-off of {claim_id}: {refused.reason}"
    else:
        paid = f"${claim['paid_amount']:,.2f}"
        output = f"Signed off by {claim['signed_off_by_name']} and paid {paid}."
        close_card(signed, step_id, "done", output, None)
        told = f"The handler confirmed. {claim_id} is signed off and paid {paid}."
    return {"messages": [HumanMessage(told)]}


def trim(content: str) -> str:
    return content if len(content) <= CARD_TEXT else content[:CARD_TEXT] + "…"


def main_input(args: dict[str, Any]) -> str:
    """What a card shows beside the tool's name: its first input."""
    return trim(str(next(iter(args.values()), "")))


def open_card(signed: SignIn, name: str, args: dict[str, Any]) -> int:
    """Record a card with our app as its step starts, and return its id."""
    started = {
        "turn_id": signed.turn_id,
        "kind": tools.kind(name),
        "name": name,
        "main_input": main_input(args),
        "inputs": args,
    }
    return api.add_step(signed.token, signed.conversation_id, started)


def close_card(  # noqa: PLR0913 - a card's ending has these parts
    signed: SignIn,
    step_id: int,
    state: str,
    output: str,
    reason: str | None,
    *,
    found: list[dict[str, Any]] | None = None,
) -> None:
    """Record how a card's step ended: done, refused or failed, with what came back
    and the files a context layer answer came from."""
    ending = {"state": state, "output": trim(output), "sources": found or []}
    api.finish_step(
        signed.token, signed.conversation_id, step_id, {**ending, "reason": reason}
    )


def sources(name: str, output: str) -> list[dict[str, Any]]:
    """The files a context layer answer came from, with their owners."""
    if tools.kind(name) != "context":
        return []
    try:
        answer = json.loads(output)
    except ValueError:
        return []
    found = answer.get("sources") if isinstance(answer, dict) else None
    return found if isinstance(found, list) else []


def card(
    request: ToolCallRequest, execute: Callable[[ToolCallRequest], Executed]
) -> Executed:
    """Run a tool call as a card that our app records as it starts and as it ends. A
    request our app or the Gateway refuses is refused, anything else that goes wrong
    failed, and either goes back to the model as an error."""
    signed = cast(SignIn, request.runtime.context)
    call = request.tool_call
    name = tools.own_name(call["name"])
    step_id = open_card(signed, name, call["args"])
    try:
        result = execute(request)
    except (harness.Refused, mcp_client.ServerRefused) as exc:
        reason = exc.reason if isinstance(exc, harness.Refused) else str(exc)
        state = "refused"
    except Exception as exc:
        reason, state = harness.error_text(exc), "failed"
    else:
        output = result.text if isinstance(result, ToolMessage) else ""
        close_card(signed, step_id, "done", output, None, found=sources(name, output))
        return result
    close_card(signed, step_id, state, "", reason)
    return ToolMessage(
        f"Error: {reason}",
        name=call["name"],
        tool_call_id=call["id"] or "",
        status="error",
    )


def build(sign_in: str, llm: BaseChatModel | None = None) -> Copilot:
    """The Copilot's graph for one turn, with its tools on the route the environment
    names now, which the Gateway gives for the handler's sign-in, and its Memory when
    the setting names one."""
    found = [*tools.lookups(), *tools.actions(), *tools.context_tools(sign_in)]
    bound = (llm or model.model()).bind_tools(found, parallel_tool_calls=False)
    nodes = Nodes(bound, model.instructions())
    builder = StateGraph(State, context_schema=SignIn)
    builder.add_node("recall", recall)
    builder.add_node("agent", nodes.agent)
    builder.add_node(
        "tools", ToolNode(found, handle_tool_errors=False, wrap_tool_call=card)
    )
    builder.add_node("confirm", confirm)
    builder.add_node("sign_off", sign_off)
    builder.add_node("remember", remember)
    builder.add_edge(START, "recall")
    builder.add_edge("recall", "agent")
    builder.add_conditional_edges("agent", after_agent, ["tools", "remember"])
    builder.add_conditional_edges("tools", after_tools, ["agent", "confirm"])
    builder.add_edge("sign_off", "agent")
    builder.add_edge("remember", END)
    return builder.compile(checkpointer=harness.checkpointer(), store=memory.store())


def settings(conversation_id: str) -> RunnableConfig:
    """The conversation's thread, with nothing of the handler's in it."""
    return {
        "recursion_limit": GRAPH_STEPS,
        "configurable": {"thread_id": conversation_id},
    }


def run(copilot: Copilot, given: Any, signed: SignIn) -> None:
    """Run the conversation's graph, saving after every step, with the sign-in in its
    context."""
    copilot.invoke(
        given, settings(signed.conversation_id), context=signed, durability="sync"
    )
