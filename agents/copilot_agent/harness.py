"""The Copilot's harness: its model on Bedrock and what a reply cost, its saver and its
Memory's store. It knows nothing about our app, and imports nothing else from the
Copilot. The claim agent has a harness of its own.
"""

import os
import threading
from collections.abc import Iterator
from functools import cache
from typing import Any, NamedTuple

from langchain_aws import ChatBedrockConverse
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models.chat_models import generate_from_stream
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore
from langgraph_checkpoint_aws import AgentCoreMemoryStore, DynamoDBSaver

NOVA = "global.amazon.nova-2-lite-v1:0"  # Our model on Bedrock, by its profile.
# Dollars per million tokens, through that profile.
NOVA_PRICES = {"input": 0.3, "cache_write": 0.3, "cache_read": 0.075, "output": 2.5}
# Bedrock takes the whole limit from our quota until a reply ends, so it's kept low.
MOST_OUTPUT_TOKENS = 8000
MODEL_TIMEOUT = 120
MODEL_RETRIES = 3
# What Bedrock's rate limits and timeouts are to LangChain, by their names.
WAITED_OUT = {
    "throttlingexception": ModelRateLimitError,
    "modelnotreadyexception": ModelRateLimitError,
    "modeltimeoutexception": ModelTimeoutError,
    "readtimeouterror": ModelTimeoutError,
    "connecttimeouterror": ModelTimeoutError,
}
STOPPED_BY_GUARDRAIL = "guardrail_intervened"  # Bedrock's stop reason.
CHECKPOINTS = "undercover_checkpoints"
# So turns that start at once build one client, one saver and one memory store.
lock = threading.Lock()


class Refused(Exception):
    """A request that was refused: who refused it, and why."""

    def __init__(self, by: str, reason: str) -> None:
        super().__init__(f"refused by {by}: {reason}")
        self.by = by
        self.reason = reason


class Guardrail(NamedTuple):
    """A guardrail on Bedrock, by its id, and the version of it to use."""

    guardrail_id: str
    version: str


class BedrockStream(ChatBedrockConverse):
    """A model on Bedrock's ConverseStream API alone, with what LangChain's client
    leaves out: one tool call to a reply when parallel tool calls are off, which
    Converse has no setting for, and LangChain's own errors for a rate limit and a
    timeout."""

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        """A reply that LangChain doesn't stream, put together from ConverseStream's
        all the same, since the client's own would call Converse."""
        return generate_from_stream(self._stream(messages, stop, run_manager, **kwargs))

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        *,
        parallel_tool_calls: bool = True,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        chunks = super()._stream(messages, stop, run_manager, **kwargs)
        try:
            yield from chunks if parallel_tool_calls else first_call_only(chunks)
        except Exception as exc:
            waited_out = WAITED_OUT.get(error_name(exc).lower())
            if waited_out is None:
                raise
            raise waited_out(str(exc)) from exc


def error_name(exc: Exception) -> str:
    """The name AWS gave an error, which starts with a small letter when it comes
    partway through a stream, or else the exception's own."""
    response = getattr(exc, "response", None) or {}
    return response.get("Error", {}).get("Code") or type(exc).__name__


def first_call_only(
    chunks: Iterator[ChatGenerationChunk],
) -> Iterator[ChatGenerationChunk]:
    """A streamed reply without the tool calls after its first."""
    first = None
    for chunk in chunks:
        message = chunk.message
        calls = message.tool_call_chunks if isinstance(message, AIMessageChunk) else []
        if calls:
            first = calls[0]["index"] if first is None else first
            if calls[0]["index"] != first:
                continue
        yield chunk


def nova(guardrail: Guardrail | None = None) -> BedrockStream:
    """Nova, behind a guardrail when it's given one, on the process's one client for
    it, which every turn shares."""
    with lock:
        return client(guardrail)


@cache
def client(guardrail: Guardrail | None) -> BedrockStream:
    """A client for Nova on Bedrock, which signs each request with the AWS CLI's
    credentials and region, or on Runtime its role's. It streams each call, whatever
    langchain-aws's own list of the models that can.

    A guardrail checks the newest message and the reply, and Bedrock holds the reply
    back until it has. Were the earlier messages checked too, one that's blocked would
    block every later turn."""
    checks = guardrail and {
        "guardrailIdentifier": guardrail.guardrail_id,
        "guardrailVersion": guardrail.version,
        "streamProcessingMode": "sync",
    }
    return BedrockStream(
        model=NOVA,
        max_tokens=MOST_OUTPUT_TOKENS,
        streaming=True,
        disable_streaming=False,
        timeout=MODEL_TIMEOUT,
        max_retries=MODEL_RETRIES,
        guardrails=checks,
        guard_last_turn_only=guardrail is not None,
    )


def blocked(reply: BaseMessage) -> bool:
    """Whether the guardrail blocked a call, the reply then being its own words."""
    return reply.response_metadata.get("stopReason") == STOPPED_BY_GUARDRAIL


def cost(reply: BaseMessage) -> float:
    """What a reply of Nova's cost in dollars. Bedrock gives none, so it's what its
    tokens come to, where input tokens written to the prompt cache, or read from it,
    have prices of their own."""
    tokens = reply.usage_metadata if isinstance(reply, AIMessage) else None
    if not tokens:
        return 0.0
    details = tokens.get("input_token_details", {})
    written = details.get("cache_creation", 0)
    read = details.get("cache_read", 0)
    counts = {
        "input": tokens["input_tokens"] - written - read,
        "cache_write": written,
        "cache_read": read,
        "output": tokens["output_tokens"],
    }
    return sum(NOVA_PRICES[kind] * count for kind, count in counts.items()) / 1_000_000


def error_text(exc: Exception) -> str:
    """An exception in one line: its type and its message."""
    return f"{type(exc).__name__}: {exc}"


def checkpointer() -> BaseCheckpointSaver:
    """The process's one saver, which every turn shares."""
    with lock:
        return saver()


@cache
def saver() -> DynamoDBSaver:
    """A saver in DynamoDB's undercover_checkpoints, at DYNAMODB_ENDPOINT when it's set
    and otherwise in the AWS CLI's account and region. Its reads are strongly
    consistent, since a turn paused on one worker is carried on by another, and it
    compresses each checkpoint, since an item can't be over 400 KB."""
    return DynamoDBSaver(
        table_name=CHECKPOINTS,
        endpoint_url=os.getenv("DYNAMODB_ENDPOINT") or None,
        enable_checkpoint_compression=True,
        consistent_read=True,
    )


def memory_store(setting: str) -> BaseStore | None:
    """The AgentCore Memory that a setting names, if any."""
    memory_id = os.getenv(setting)
    if not memory_id:
        return None
    with lock:
        return agentcore(memory_id)


@cache
def agentcore(memory_id: str) -> AgentCoreMemoryStore:
    """The process's store in an AgentCore Memory, in the AWS CLI's region."""
    return AgentCoreMemoryStore(memory_id=memory_id)
