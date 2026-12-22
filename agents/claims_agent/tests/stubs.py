"""A stub chat model for the agent's tests, which never call a real model."""

import json
from collections.abc import Callable, Iterable, Iterator
from itertools import repeat
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda

from agents.claims_agent import harness
from api import db


class StubModel(BaseChatModel):
    """Gives scripted replies and raises any exception in the script.

    It keeps what it was sent and the settings its tools were bound with.
    """

    script: Iterator[Any]
    received: list[list[BaseMessage]] = []
    bound: list[dict[str, Any]] = []

    @property
    def _llm_type(self) -> str:
        return "stub"

    def bind_tools(self, tools, **kwargs):
        self.bound.append({**kwargs, "tools": [tool.name for tool in tools]})
        return self

    def with_structured_output(self, schema, **kwargs):
        return self | RunnableLambda(read)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.received.append(messages)
        reply = next(self.script)
        if isinstance(reply, BaseException):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply.model_copy())])


def read(reply: AIMessage) -> dict[str, Any]:
    """A reply as Structured Outputs give it, with what its text holds as JSON."""
    try:
        parsed = json.loads(reply.text)
    except ValueError:
        parsed = None
    return {"raw": reply, "parsed": parsed, "parsing_error": None}


def screened(found: bool, reason: str = "Nothing of the kind.") -> AIMessage:
    """The security check's answer on a claim."""
    return AIMessage(json.dumps({"reason": reason, "instructions_found": found}))


def call(name: str, **args: Any) -> AIMessage:
    """A reply that calls one tool."""
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"{name}-call"}]
    )


def decide(
    decision: str,
    payout: float = 0.0,
    reason: str = "The wording settles it.",
    section: str = "Section 3, Trip Delay",
) -> AIMessage:
    """A reply that records a decision."""
    return call(
        "record_decision",
        decision=decision,
        payout=payout,
        reason=reason,
        section=section,
    )


def approve(
    claim_id: str,
    payout: float,
    reason: str = "The costs are covered.",
    section: str = "Section 3, Trip Delay",
) -> AIMessage:
    """A reply that works out a payout on a claim, as medical costs less the plan's
    deductible, and approves it."""
    line = {
        "description": "Covered costs",
        "amount": payout + deductible(claim_id),
        "kind": "expense",
    }
    worked_out = call("calculate_payout", benefit="emergency_medical", lines=[line])
    decided = decide("approve", payout, reason, section)
    return AIMessage("", tool_calls=[*worked_out.tool_calls, *decided.tool_calls])


def deductible(claim_id: str) -> float:
    """What the plan takes off a medical payout on a claim, or an evaluation's copy."""
    claims = {c["claim_id"]: c for c in db.load("claims.json")}
    policies = {p["policy_id"]: p for p in db.load("policies.json")}
    plans = {p["plan"]: p for p in db.load_context("plans.yaml")["plans"]}
    return plans[policies[claims[claim_id[:8]]["policy_id"]]["plan"]]["deductible"]


def stub(*replies: AIMessage | BaseException) -> StubModel:
    return StubModel(script=iter(replies))


def endless(reply: AIMessage | BaseException) -> StubModel:
    """A model that gives the same reply for ever."""
    return StubModel(script=repeat(reply))


def during(happens: Callable[[], object], replies: Iterable[Any]) -> StubModel:
    """A model that gives these replies, with something happening in its first call."""

    def script() -> Iterator[Any]:
        happens()
        yield from replies

    return StubModel(script=script())


def costing(reply: AIMessage, input_tokens: int, output_tokens: int) -> AIMessage:
    """The reply with its tokens, as Nova's on Bedrock, which reports no cost: it's
    what the tokens come to, at $0.30 a million in and $2.50 out."""
    return reply.model_copy(
        update={
            "usage_metadata": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
            "response_metadata": {"model_name": harness.NOVA},
        }
    )
