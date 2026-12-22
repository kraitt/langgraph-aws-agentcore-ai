"""A stub chat model for the Copilot's tests, which never call a real model."""

from collections.abc import Iterator
from itertools import repeat
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agents.copilot_agent import harness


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

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.received.append(messages)
        reply = next(self.script)
        if isinstance(reply, BaseException):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply.model_copy())])


def call(name: str, **args: Any) -> AIMessage:
    """A reply that calls one tool."""
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"{name}-call"}]
    )


def stub(*replies: AIMessage | BaseException) -> StubModel:
    return StubModel(script=iter(replies))


def endless(reply: AIMessage | BaseException) -> StubModel:
    """A model that gives the same reply for ever."""
    return StubModel(script=repeat(reply))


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
