"""The harness: the model, a durable agent as a hand-written graph, its savers, and
running agents and tracing their work.

It knows nothing about claims and imports nothing else from the agent. UnderCover's
own code reaches LangChain's agents and LangGraph only through this module, apart
from the dispatcher, which is a LangGraph graph of its own.
"""

import contextvars
import json
import os
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Annotated, Any, Literal, Protocol, TypedDict

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    HumanInTheLoopMiddleware,
    InterruptOnConfig,
    ModelCallLimitMiddleware,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
)
from langchain_aws import ChatBedrockConverse
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.language_models.chat_models import generate_from_stream
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.types import INTERRUPT
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore
from langgraph.types import Command, StateSnapshot, interrupt
from langgraph_checkpoint_aws import AgentCoreMemoryStore, DynamoDBSaver
from pydantic import BaseModel, ValidationError

# Our models, each on Bedrock by its inference profile, or by its model in the region:
# DeepSeek, Gemma and Nemotron, which have no profile, and Opus and Sonnet, whose
# models London alone has without one.
NOVA = "global.amazon.nova-2-lite-v1:0"
OPUS = "anthropic.claude-opus-4-6-v1"
SONNET = "anthropic.claude-sonnet-4-6"
ERGO = "global.amazon.ergo-1.0"
DEEPSEEK = "deepseek.v3.2"
GEMMA = "google.gemma-3-27b-it"
NEMOTRON = "nvidia.nemotron-super-3-120b"
CLAUDE = {OPUS, SONNET}  # The ones that are sent an effort.
# Dollars per million tokens, through those profiles. Opus's and Sonnet's are London's,
# a tenth more than their global profiles'. DeepSeek's are Stockholm's, since Bedrock
# lists none for London, and it has no prompt cache. Gemma's and Nemotron's are
# London's, and they have none either.
BEDROCK_PRICES = {
    NOVA: {
        "input": 0.3,
        "cache_write": 0.3,
        "cache_read": 0.075,
        "output": 2.5,
    },
    OPUS: {"input": 5.5, "cache_write": 6.875, "cache_read": 0.55, "output": 27.5},
    SONNET: {"input": 3.3, "cache_write": 4.125, "cache_read": 0.33, "output": 16.5},
    ERGO: {"input": 1.0, "cache_write": 1.25, "cache_read": 0.03, "output": 3.0},
    DEEPSEEK: {"input": 0.74, "cache_write": 0.74, "cache_read": 0.74, "output": 2.22},
    GEMMA: {"input": 0.36, "cache_write": 0.36, "cache_read": 0.36, "output": 0.59},
    NEMOTRON: {"input": 0.23, "cache_write": 0.23, "cache_read": 0.23, "output": 1.01},
}
# Bedrock takes the whole limit from our quota until a reply ends, so it's kept low.
MOST_OUTPUT_TOKENS = 8000
# What Bedrock's errors that are worth waiting out are to LangChain, by their names.
WAITED_OUT = {
    "throttlingexception": ModelRateLimitError,
    "modelnotreadyexception": ModelRateLimitError,
    "modeltimeoutexception": ModelTimeoutError,
    "readtimeouterror": ModelTimeoutError,
    "connecttimeouterror": ModelTimeoutError,
}
DEFAULT_EFFORT = "default"  # The model's own default: no reasoning effort is sent.
MODEL_TIMEOUT = 120
MODEL_RETRIES = 3
CHECKPOINTS = "undercover_checkpoints"
# So claim runs that start at once build one saver, one memory store and one client.
lock = threading.Lock()
GRAPH_STEPS = 100  # Each model call is two steps of a durable agent's graph.

type Agent = CompiledStateGraph[Any, Any, Any, Any]
type Route = Literal["agent", "wait", "act", "end"]


class UnknownModel(Exception):
    """A model that isn't one of ours on Bedrock, such as one a version from older
    records still names."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"{name} isn't one of our models on Bedrock. Run npm run seed to use the "
            "models in data/models.json."
        )


class ModelCallLimitExceeded(Exception):
    """An agent made as many model calls as it may, and asked for another."""


class Stopped(Exception):
    """An agent's work was stopped, and it asked for another model call."""


class Refused(Exception):
    """A tool call that was refused: who refused it, and why."""

    def __init__(self, by: str, reason: str) -> None:
        super().__init__(f"refused by {by}: {reason}")
        self.by = by
        self.reason = reason


class State(TypedDict):
    """What a durable agent keeps, saved after every step."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: int


class Usage(TypedDict):
    """A model reply's tokens, and its cost in dollars."""

    input_tokens: int
    output_tokens: int
    cost: float


class ModelSettings(TypedDict):
    """A model and its reasoning effort, or `default` for none sent."""

    model: str
    reasoning_effort: str


class Work(Protocol):
    """What a durable agent's user does at each step of its graph."""

    def check(self) -> bool:
        """Whether the agent may start on the work."""
        ...

    def may_call(self) -> bool:
        """Whether the agent may make another model call."""
        ...

    def record(self, messages: Sequence[BaseMessage]) -> None:
        """Record new messages of the agent's work."""
        ...

    def used(self, usage: Usage) -> None:
        """Record what one model call used."""
        ...

    def route(self) -> Route:
        """Where the work goes once the tools have run, a person has answered or the
        action is done."""
        ...

    def remember(self, store: BaseStore) -> None:
        """Save what to remember of the work, at its end."""
        ...

    def pending(self) -> Any:
        """What the work waits on a person for."""
        ...

    def answered(self, answer: Any) -> str | None:
        """Take the person's answer, and return any message it has for the agent, which
        then works on."""
        ...

    def act(self) -> None:
        """Take the action the work ends with."""
        ...


class Watch(Protocol):
    """What a supervised agent's user does around each of its model calls."""

    def may_call(self) -> bool:
        """Whether the agent may make another model call."""
        ...

    def used(self, usage: Usage) -> None:
        """Record what one model call used."""
        ...


def model_settings(chosen: Mapping[str, Any]) -> ModelSettings:
    """The model and effort chosen, such as a version's."""
    return {"model": chosen["model"], "reasoning_effort": chosen["reasoning_effort"]}


def model(
    settings: ModelSettings,
    timeout: int = MODEL_TIMEOUT,
    retries: int = MODEL_RETRIES,
) -> BaseChatModel:
    """Return the model in the settings, on Bedrock: Nova, Opus, Sonnet, Ergo, DeepSeek,
    Gemma or Nemotron. Only Opus and Sonnet are sent an effort, since our records
    offer the others at their defaults alone. Any other model is refused, since we have
    no prices for it."""
    name, effort = settings["model"], settings["reasoning_effort"]
    if name not in BEDROCK_PRICES:
        raise UnknownModel(name)
    with lock:
        return bedrock(
            name, effort if name in CLAUDE else DEFAULT_EFFORT, timeout, retries
        )


class BedrockStream(ChatBedrockConverse):
    """A model on Bedrock's ConverseStream API alone, with what LangChain's client
    leaves out: one tool call to a reply when parallel tool calls are off, which
    Converse has no setting for, LangChain's own errors for a rate limit and a timeout,
    and requests to Claude without what another model thought before, which it refuses
    since it didn't sign it."""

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

    def with_structured_output(
        self, schema: Any, *, strict: bool | None = None, **kwargs: Any
    ) -> Runnable[LanguageModelInput, Any]:
        """The answer as a call to a tool the model has to use, which Nova gives, and
        which isn't strict."""
        return super().with_structured_output(
            schema, method="function_calling", **kwargs
        )

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        *,
        parallel_tool_calls: bool = True,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        if self.provider == "anthropic":
            messages = [
                message
                if message.response_metadata.get("model_name") == self.model_id
                else without_reasoning(message)
                for message in messages
            ]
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


def without_reasoning(message: BaseMessage) -> BaseMessage:
    """A message without its reasoning, the rest of it as it was."""
    if not isinstance(message.content, list):
        return message
    kept = [
        block
        for block in message.content
        if isinstance(block, str) or block.get("type") != "reasoning_content"
    ]
    return message.model_copy(update={"content": kept})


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


@cache
def bedrock(name: str, effort: str, timeout: int, retries: int) -> BedrockStream:
    """The process's client for a model on Bedrock at an effort, which signs each
    request with the AWS CLI's credentials and region, or on Runtime its role's. It
    streams each call, whatever langchain-aws's own list of the models that can. The
    effort goes as fields of Claude's own, which turn on its adaptive thinking too:
    without them it doesn't think. data/models.json has the ones we allow."""
    sent = None
    if effort != DEFAULT_EFFORT:
        sent = {"thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}
    return BedrockStream(
        model=name,
        additional_model_request_fields=sent,
        max_tokens=MOST_OUTPUT_TOKENS,
        streaming=True,
        disable_streaming=False,
        timeout=timeout,
        max_retries=retries,
    )


def structured[Answer: BaseModel](
    llm: BaseChatModel, schema: type[Answer], messages: Sequence[BaseMessage]
) -> tuple[Answer | None, Usage]:
    """Ask a model for an answer in a schema, as a call to a tool it has to use.
    Returns the answer, or None when it can't be read, and what the call used. The
    schema goes as JSON, since given the class the client raises on an answer it can't
    read, and what the call used is lost."""
    asked = llm.with_structured_output(schema.model_json_schema(), include_raw=True)
    result: Any = asked.invoke(list(messages))
    try:
        answer = schema.model_validate(result["parsed"])
    except ValidationError:
        answer = None
    return answer, usage(result["raw"])


def error_text(exc: Exception) -> str:
    """An exception in one line: its type and its message."""
    return f"{type(exc).__name__}: {exc}"


def config(thread_id: str) -> RunnableConfig:
    """The config for a run on a thread."""
    return {"configurable": {"thread_id": thread_id}}


def steps(message: BaseMessage) -> Iterator[dict[str, str]]:
    """The steps one message of the agent's work adds to its trace."""
    if isinstance(message, ToolMessage):
        if message.artifact:
            yield message.artifact
            return
        yield {
            "kind": "tool_result",
            "name": message.name or "",
            "content": message.text,
        }
        return
    if message.text:
        yield {"kind": "message", "name": "agent", "content": message.text}
    if isinstance(message, AIMessage):
        for call in message.tool_calls:
            yield {
                "kind": "tool_call",
                "name": call["name"],
                "content": json.dumps(call["args"]),
            }


def usage(reply: BaseMessage) -> Usage:
    """A reply's tokens, and its cost: Bedrock gives none, so what the tokens come to
    at the model's prices."""
    tokens = reply.usage_metadata if isinstance(reply, AIMessage) else None
    if not tokens:
        return {"input_tokens": 0, "output_tokens": 0, "cost": 0.0}
    return {
        "input_tokens": tokens["input_tokens"],
        "output_tokens": tokens["output_tokens"],
        "cost": bedrock_cost(reply.response_metadata["model_name"], tokens),
    }


def bedrock_cost(name: str, tokens: UsageMetadata) -> float:
    """What a model's reply cost on Bedrock, where input tokens written to the prompt
    cache, or read from it, have prices of their own."""
    prices = BEDROCK_PRICES[name]
    details = tokens.get("input_token_details", {})
    written = details.get("cache_creation", 0)
    read = details.get("cache_read", 0)
    counts = {
        "input": tokens["input_tokens"] - written - read,
        "cache_write": written,
        "cache_read": read,
        "output": tokens["output_tokens"],
    }
    return sum(prices[kind] * count for kind, count in counts.items()) / 1_000_000


def refusal(name: str, refused: Refused) -> dict[str, str]:
    """The step a refusal adds to the trace."""
    content = json.dumps({"by": refused.by, "reason": refused.reason})
    return {"kind": "refusal", "name": name, "content": content}


def run_tool(tools: dict[str, BaseTool], call: ToolCall) -> ToolMessage:
    """Run one tool call. A tool that raises gives the model an error it can read, and
    one that's refused adds a refusal to the trace. A tool's artifact is the step it
    adds in place of its result."""
    name = call["name"]
    step = None
    try:
        return tools[name].invoke({**call, "type": "tool_call"})
    except Refused as exc:
        output = f"Error: {exc}"
        step = refusal(name, exc)
    except Exception as exc:
        output = f"Error: {name} failed with {error_text(exc)}"
    return ToolMessage(
        output,
        name=name,
        tool_call_id=call["id"] or "",
        status="error",
        artifact=step,
    )


@dataclass
class Nodes:
    """The nodes of a durable agent's graph, and where the work goes after each."""

    llm: Runnable[LanguageModelInput, AIMessage]
    tools: dict[str, BaseTool]
    system: SystemMessage
    limit: int
    work: Work
    store: BaseStore | None

    def check(self, state: State) -> Command[Literal["agent", "__end__"]]:
        first: Literal["agent", "__end__"] = "agent" if self.work.check() else "__end__"
        return Command(goto=first)

    def agent(self, state: State) -> dict[str, Any]:
        if not self.work.may_call():
            raise Stopped("The agent may make no more model calls")
        calls = state["model_calls"] + 1
        if calls > self.limit:
            raise ModelCallLimitExceeded(f"The agent may make {self.limit} model calls")
        reply = self.llm.invoke([self.system, *state["messages"]])
        self.work.used(usage(reply))
        self.work.record([reply])
        return {"messages": [reply], "model_calls": calls}

    def run_tools(self, state: State) -> dict[str, Any]:
        last = state["messages"][-1]
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        results = [run_tool(self.tools, call) for call in calls]
        self.work.record(results)
        return {"messages": results}

    def remember(self, state: State) -> dict[str, Any]:
        if self.store:
            self.work.remember(self.store)
        return {}

    def wait(self, state: State) -> dict[str, Any]:
        message = self.work.answered(interrupt(self.work.pending()))
        if message is None:
            return {}
        return {"messages": [HumanMessage(message)], "model_calls": 0}

    def act(self, state: State) -> dict[str, Any]:
        self.work.act()
        return {}

    def after_agent(self, state: State) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    def where_next(self, state: State) -> str:
        route = self.work.route()
        return "remember" if route == "end" else route


def durable_agent(  # noqa: PLR0913 - each part is the caller's to choose
    llm: BaseChatModel,
    tools: Sequence[BaseTool],
    system_prompt: str,
    limit: int,
    *,
    work: Work,
    store: BaseStore | None = None,
) -> Agent:
    """An agent as a graph of its own, saved after every step by the checkpointer,
    with a store for what it remembers from one thread to the next, if any.

    The check node asks the work whether to start, once, since its answer is saved with
    the step. The agent node calls the model with the tools, the tools node runs its
    calls in order, and after the tools, a wait or an action, the work says where to go:
    back to the agent, to wait for a person, to act, or to the end, where the work is
    remembered. A person's answer may be a message for the agent, which then has its
    full limit of model calls again. Once the work says the agent may make no more model
    calls, the agent node raises Stopped before its next, so the thread can carry on
    from there. The wait has nothing before its interrupt(), and acting and remembering
    are nodes of their own, so a resume repeats only the node it stopped in.
    """
    by_name = {tool.name: tool for tool in tools}
    system = SystemMessage(system_prompt)
    nodes = Nodes(llm.bind_tools(tools), by_name, system, limit, work, store)
    builder = StateGraph(State)
    builder.add_node("check", nodes.check)
    builder.add_node("agent", nodes.agent)
    builder.add_node("tools", nodes.run_tools)
    builder.add_node("wait", nodes.wait)
    builder.add_node("act", nodes.act)
    builder.add_node("remember", nodes.remember)
    builder.add_edge(START, "check")
    builder.add_conditional_edges("agent", nodes.after_agent, ["tools", END])
    anywhere = ["agent", "wait", "act", "remember"]
    for node in ["tools", "wait", "act"]:
        builder.add_conditional_edges(node, nodes.where_next, anywhere)
    builder.add_edge("remember", END)
    return builder.compile(checkpointer=checkpointer(), store=store)


def checkpointer() -> BaseCheckpointSaver:
    """The process's one saver, which every run of a graph shares."""
    with lock:
        return saver()


@cache
def saver() -> DynamoDBSaver:
    """A saver in DynamoDB's undercover_checkpoints, at DYNAMODB_ENDPOINT when it's set
    and otherwise in the AWS CLI's account and region. Its reads are strongly
    consistent, since a thread paused on one worker is resumed on another, and it
    compresses each checkpoint, since an item can't be over 400 KB."""
    return DynamoDBSaver(
        table_name=CHECKPOINTS,
        endpoint_url=os.getenv("DYNAMODB_ENDPOINT") or None,
        enable_checkpoint_compression=True,
        consistent_read=True,
    )


def memory_store() -> BaseStore | None:
    """The AgentCore Memory that UNDERCOVER_CLAIMS_MEMORY_ID names, if any."""
    memory_id = os.getenv("UNDERCOVER_CLAIMS_MEMORY_ID")
    if not memory_id:
        return None
    with lock:
        return agentcore(memory_id)


@cache
def agentcore(memory_id: str) -> AgentCoreMemoryStore:
    """The process's store in an AgentCore Memory, in the AWS CLI's region."""
    return AgentCoreMemoryStore(memory_id=memory_id)


def with_steps(settings: RunnableConfig) -> RunnableConfig:
    """The settings, with a durable agent's limit on steps unless they set one."""
    return {"recursion_limit": GRAPH_STEPS, **settings}


def invoke(agent: Agent, given: Any, settings: RunnableConfig) -> None:
    """Run a durable agent, saving after every step. It runs in a fresh context, so
    when another graph's node starts it, it is still the root of its own run."""
    contextvars.Context().run(
        agent.invoke, given, with_steps(settings), durability="sync"
    )


def start(agent: Agent, request: str, settings: RunnableConfig) -> None:
    """Start a durable agent on a request, on the thread in the settings."""
    invoke(agent, {"messages": [HumanMessage(request)], "model_calls": 0}, settings)


def carry_on(agent: Agent, settings: RunnableConfig) -> None:
    """Carry on with a thread from its last saved step."""
    invoke(agent, None, settings)


def resume(agent: Agent, answer: Any, settings: RunnableConfig) -> None:
    """Resume a thread that waits on a person, with their answer."""
    invoke(agent, Command(resume=answer), settings)


def paused(thread_id: str) -> bool:
    """Whether a thread waits on a person."""
    settings: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    found = checkpointer().get_tuple(settings)
    writes = found.pending_writes if found else None
    return any(channel == INTERRUPT for _, channel, _ in writes or [])


def saved(agent: Agent, settings: RunnableConfig) -> StateSnapshot:
    """A thread's saved state: its values, the nodes it runs next, and what it waits on
    a person for."""
    return agent.get_state(settings)


class Watched(AgentMiddleware):
    """One tool call to a reply, each reply's tokens and cost recorded, and no model
    call once the work may make no more: the agent ends with a note instead."""

    def __init__(self, watch: Watch) -> None:
        super().__init__()
        self.watch = watch

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse | AIMessage:
        if not self.watch.may_call():
            return AIMessage("I've stopped: I may make no more model calls.")
        settings = {**request.model_settings, "parallel_tool_calls": False}
        response = handler(request.override(model_settings=settings))
        for message in response.result:
            if isinstance(message, AIMessage):
                self.watch.used(usage(message))
        return response


def needs_approval(check: Callable[[Mapping[str, Any]], bool]) -> InterruptOnConfig:
    """A tool whose calls wait for a person's approval or rejection, when the check
    of their arguments says so."""

    def when(request: ToolCallRequest) -> bool:
        return check(request.tool_call["args"])

    return {"allowed_decisions": ["approve", "reject"], "when": when}


def supervised_agent(  # noqa: PLR0913 - each part is the caller's to choose
    llm: BaseChatModel,
    tools: Sequence[BaseTool],
    system_prompt: str,
    limit: int,
    *,
    approvals: Mapping[str, Callable[[Mapping[str, Any]], bool]],
    watch: Watch,
) -> Agent:
    """A LangChain agent whose chosen tools wait for a person, and whose model calls
    are watched and limited, saved after every step by the checkpointer. The limit
    counts the calls on its thread, saved with it; past it, the agent ends."""
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        Watched(watch),
        ModelCallLimitMiddleware(thread_limit=limit, exit_behavior="end"),
        HumanInTheLoopMiddleware(
            interrupt_on={
                name: needs_approval(check) for name, check in approvals.items()
            }
        ),
    ]
    return create_agent(
        model=llm,
        tools=list(tools),
        system_prompt=system_prompt,
        middleware=middleware,
        checkpointer=checkpointer(),
    )


def ask(agent: Agent, request: str, settings: RunnableConfig) -> None:
    """Start a supervised agent on a request, on the thread in the settings."""
    invoke(agent, {"messages": [HumanMessage(request)]}, settings)


def answer(decision: Literal["approve", "reject"], reason: str | None) -> Any:
    """A person's answer to a supervised agent waiting on a tool call."""
    if decision == "approve":
        return {"decisions": [{"type": "approve"}]}
    return {"decisions": [{"type": "reject", "message": reason}]}


def waiting_on(agent: Agent, settings: RunnableConfig) -> list[Any]:
    """What a thread waits on a person for, if anything."""
    return [waiting.value for waiting in saved(agent, settings).interrupts]
