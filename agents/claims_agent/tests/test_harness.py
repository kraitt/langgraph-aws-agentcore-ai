import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError
from langchain_aws import ChatBedrockConverse
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph_checkpoint_aws import DynamoDBSaver
from pydantic import BaseModel
from urllib3 import HTTPConnectionPool
from urllib3.exceptions import ReadTimeoutError as URLLib3ReadTimeoutError

from agents.claims_agent import harness
from agents.claims_agent.tests.bedrock import called, calls, failing, says, thinks
from api import db

NOVA: harness.ModelSettings = {
    "model": "global.amazon.nova-2-lite-v1:0",
    "reasoning_effort": "default",
}
OPUS: harness.ModelSettings = {
    "model": "anthropic.claude-opus-4-6-v1",
    "reasoning_effort": "low",
}
SONNET: harness.ModelSettings = {
    "model": "anthropic.claude-sonnet-4-6",
    "reasoning_effort": "low",
}
ERGO: harness.ModelSettings = {
    "model": "global.amazon.ergo-1.0",
    "reasoning_effort": "default",
}
DEEPSEEK: harness.ModelSettings = {
    "model": "deepseek.v3.2",
    "reasoning_effort": "default",
}
GEMMA: harness.ModelSettings = {
    "model": "google.gemma-3-27b-it",
    "reasoning_effort": "default",
}
NEMOTRON: harness.ModelSettings = {
    "model": "nvidia.nemotron-super-3-120b",
    "reasoning_effort": "default",
}
CHECKPOINTER = harness.checkpointer  # The real one, before any test stands in for it.


def on_bedrock(chosen: harness.ModelSettings, **settings: int) -> harness.BedrockStream:
    llm = harness.model(harness.model_settings(chosen), **settings)
    assert isinstance(llm, harness.BedrockStream)
    return llm


def nova(**settings: int) -> harness.BedrockStream:
    return on_bedrock(NOVA, **settings)


def opus(effort: str = "low") -> harness.BedrockStream:
    return on_bedrock({**OPUS, "reasoning_effort": effort})


@pytest.mark.usefixtures("bedrock")
def test_nova_is_on_bedrock():
    assert harness.model_settings({**NOVA, "version": 2}) == NOVA
    for chosen, timeout, retries in [
        (nova(), 120, 3),
        (nova(timeout=300, retries=5), 300, 5),
    ]:
        assert chosen.model_id == "global.amazon.nova-2-lite-v1:0"
        assert "127.0.0.1" in chosen.client.meta.endpoint_url
        settings = chosen.client.meta.config
        assert settings.read_timeout == settings.connect_timeout == timeout
        assert settings.retries["total_max_attempts"] == retries + 1


@pytest.mark.usefixtures("bedrock")
def test_nova_s_client_is_made_once():
    assert nova() is nova()


@pytest.mark.usefixtures("bedrock")
def test_any_other_model_is_refused():
    """Such as one a version in older records still names."""
    other = {"model": "deepseek/deepseek-v4.1-flash", "reasoning_effort": "low"}
    with pytest.raises(harness.UnknownModel, match="npm run seed"):
        harness.model(harness.model_settings(other))


def weather(city: str) -> str:
    """Get the weather in a city."""
    return f"Sunny in {city}"


def test_nova_streams_a_tool_call_and_is_sent_its_reasoning_back(bedrock):
    bedrock.replies(thinks(0), calls(1, "Rome"), stop="tool_use")
    bedrock.replies(says(0, "It's ", "sunny."))
    llm = nova().bind_tools([weather])

    asked = HumanMessage("What's the weather in Rome?")
    reply = llm.invoke([asked])
    assert [(c["name"], c["args"]) for c in reply.tool_calls] == [
        ("weather", {"city": "Rome"})
    ]
    answer = llm.invoke([asked, reply, ToolMessage("Sunny", tool_call_id="call_1")])
    assert answer.text == "It's sunny."

    (path, headers, first), (_, _, second) = bedrock.requests
    assert path == "/model/global.amazon.nova-2-lite-v1%3A0/converse-stream"
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 ")
    assert "/eu-west-2/bedrock/aws4_request" in headers["Authorization"]
    tool = first["toolConfig"]["tools"][0]
    assert tool["toolSpec"]["name"] == "weather"
    _, sent, result = second["messages"]
    thought, called, *_ = sent["content"]
    assert thought["reasoningContent"]["reasoningText"] == {
        "text": "Let me look.",
        "signature": "sealed",
    }
    assert called["toolUse"]["input"] == {"city": "Rome"}
    assert result["content"][0]["toolResult"]["toolUseId"] == "call_1"


def test_nova_is_given_a_limit_and_no_cache_points(bedrock):
    """It caches by itself. Bedrock takes the whole of a reply's limit from our quota
    until the reply ends."""
    bedrock.replies(says(0, "Hello."))
    asked = [SystemMessage("You work claims."), HumanMessage("Hello")]
    nova().bind_tools([weather]).invoke(asked)
    [(_, _, body)] = bedrock.requests
    assert body["inferenceConfig"] == {"maxTokens": 8000}
    assert "cachePoint" not in json.dumps(body)


@pytest.mark.parametrize(
    "model",
    [NOVA, ERGO, DEEPSEEK, GEMMA, NEMOTRON],
    ids=["nova", "ergo", "deepseek", "gemma", "nemotron"],
)
def test_only_claude_is_sent_an_effort(bedrock, model: harness.ModelSettings):
    """Our records offer each at its default only."""
    for effort in ["default", "low", "none"]:
        bedrock.replies(says(0, "Hello."))
        assert harness.model({**model, "reasoning_effort": effort}).invoke("Hello")
    for path, _, body in bedrock.requests:
        assert path.startswith(f"/model/{model['model'].replace(':', '%3A')}/")
        assert "additionalModelRequestFields" not in body


@pytest.mark.parametrize(
    "model",
    [NOVA, OPUS, SONNET, ERGO, DEEPSEEK, GEMMA, NEMOTRON],
    ids=["nova", "opus", "sonnet", "ergo", "deepseek", "gemma", "nemotron"],
)
def test_every_model_is_called_on_converse_stream_alone(bedrock, model):
    """Called at once or in the background, and even when LangChain doesn't stream the
    call, where LangChain's own client would call Converse."""
    llm = on_bedrock(model)
    unstreamed = harness.BedrockStream(model=model["model"], disable_streaming=True)
    for asked in [
        lambda: llm.invoke("Hello"),
        lambda: asyncio.run(llm.ainvoke("Hello")),
        lambda: unstreamed.invoke("Hello"),
    ]:
        bedrock.replies(says(0, "Hel", "lo."))
        assert asked().text == "Hello."
    assert llm.disable_streaming is False
    stream = f"/model/{model['model'].replace(':', '%3A')}/converse-stream"
    assert [path for path, _, _ in bedrock.requests] == [stream] * 3


@pytest.mark.parametrize(
    ("settings", "cities"),
    [({"parallel_tool_calls": False}, ["Rome"]), ({}, ["Rome", "Oslo"])],
    ids=["off", "on"],
)
def test_with_parallel_tool_calls_off_a_reply_has_its_first_call_only(
    bedrock, settings, cities
):
    """Converse has no setting for it, so the calls after the first are left out of
    the reply, and of what the model is sent back."""
    bedrock.replies(thinks(0), calls(1, "Rome"), calls(2, "Oslo"), stop="tool_use")
    bedrock.replies(says(0, "Done."))
    llm = nova().bind_tools([weather], **settings)
    reply = llm.invoke("Weather?")
    assert [call["args"]["city"] for call in reply.tool_calls] == cities
    assert harness.usage(reply)["output_tokens"] == 100

    results = [ToolMessage("Sunny", tool_call_id=c["id"]) for c in reply.tool_calls]
    llm.invoke([HumanMessage("Weather?"), reply, *results])
    sent = bedrock.requests[1][2]["messages"][1]["content"]
    assert len([block for block in sent if "toolUse" in block]) == len(cities)


def test_nova_s_cost_is_its_tokens_at_bedrock_s_prices(bedrock):
    """500 fresh at $0.30, 500 written to the cache at $0.30, 1,000 read from it at
    $0.075 and 100 out at $2.50, each a million tokens."""
    bedrock.replies(says(0, "Hello."))
    assert harness.usage(nova().invoke("Hello")) == {
        "input_tokens": 2000,
        "output_tokens": 100,
        "cost": pytest.approx(0.000625),
    }


@pytest.mark.parametrize(
    "model",
    [NOVA, OPUS, SONNET, ERGO, DEEPSEEK, GEMMA, NEMOTRON],
    ids=["nova", "opus", "sonnet", "ergo", "deepseek", "gemma", "nemotron"],
)
def test_bedrock_s_prices_are_the_ones_our_records_show(model):
    [found] = [m for m in db.load("models.json") if m["model"] == model["model"]]
    prices = harness.BEDROCK_PRICES[model["model"]]
    assert found["input_price"] == prices["input"]
    assert found["output_price"] == prices["output"]


@pytest.mark.parametrize("model", [OPUS, SONNET], ids=["opus", "sonnet"])
def test_claude_is_on_bedrock_with_its_effort_and_no_cache_points(
    bedrock, model: harness.ModelSettings
):
    """It thinks at the effort it's sent, and without one it doesn't think."""
    asked = [SystemMessage("You work claims."), HumanMessage("Hello")]
    for effort in ["low", "medium", "default"]:
        bedrock.replies(says(0, "Hello."))
        llm = on_bedrock({**model, "reasoning_effort": effort})
        llm.bind_tools([weather]).invoke(asked)
    for (path, _, body), effort in zip(
        bedrock.requests, ["low", "medium", None], strict=True
    ):
        assert path == f"/model/{model['model']}/converse-stream"
        assert body["inferenceConfig"] == {"maxTokens": 8000}
        assert "cachePoint" not in json.dumps(body)
        assert body.get("additionalModelRequestFields") == (
            effort
            and {"thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}
        )


@pytest.mark.usefixtures("bedrock")
def test_each_model_and_effort_on_bedrock_has_a_client_of_its_own():
    assert opus() is opus()
    assert len({id(llm) for llm in [nova(), opus("low"), opus("medium")]}) == 3


def test_opus_is_sent_its_own_thinking_back(bedrock):
    """Claude carries on from what it thought before a tool call, as it signed it."""
    bedrock.replies(thinks(0), calls(1, "Rome"), stop="tool_use")
    bedrock.replies(says(0, "It's sunny."))
    llm = opus().bind_tools([weather])
    asked = HumanMessage("What's the weather in Rome?")
    reply = llm.invoke([asked])
    llm.invoke([asked, reply, ToolMessage("Sunny", tool_call_id="call_1")])
    thought, call = bedrock.requests[1][2]["messages"][1]["content"]
    assert thought["reasoningContent"]["reasoningText"] == {
        "text": "Let me look.",
        "signature": "sealed",
    }
    assert call["toolUse"]["input"] == {"city": "Rome"}


@pytest.mark.parametrize(
    "thought",
    [thinks(0), thinks(0)[:1]],
    ids=["signed", "unsigned"],
)
@pytest.mark.parametrize("said", [[], says(1, "I'll look.")], ids=["silent", "said"])
def test_opus_isnt_sent_another_model_s_thinking(bedrock, thought, said):
    """A claim sent back may carry on with a model chosen since, and Claude refuses
    thinking it didn't sign. The reply itself keeps it."""
    bedrock.replies(thought, said, calls(2, "Rome"), stop="tool_use")
    bedrock.replies(says(0, "It's sunny."))
    asked = HumanMessage("What's the weather in Rome?")
    reply = nova().bind_tools([weather]).invoke([asked])
    result = ToolMessage("Sunny", tool_call_id="call_2")
    opus().bind_tools([weather]).invoke([asked, reply, result])
    assert "Let me look." in json.dumps(reply.content)
    _, sent, result = bedrock.requests[1][2]["messages"]
    assert "reasoningContent" not in json.dumps(sent)
    *text, call = sent["content"]
    assert text == ([{"text": "I'll look."}] if said else [])
    assert call["toolUse"]["input"] == {"city": "Rome"}
    assert result["content"][0]["toolResult"]["toolUseId"] == "call_2"


def test_opus_s_cost_is_its_tokens_at_its_own_prices(bedrock):
    """500 fresh at $5.50, 500 written to the cache at $6.875, 1,000 read from it at
    $0.55 and 100 out at $27.50, each a million tokens."""
    bedrock.replies(says(0, "Hello."))
    assert harness.usage(opus().invoke("Hello"))["cost"] == pytest.approx(0.0094875)


def test_sonnet_s_cost_is_its_tokens_at_its_own_prices(bedrock):
    """500 fresh at $3.30, 500 written to the cache at $4.125, 1,000 read from it at
    $0.33 and 100 out at $16.50, each a million tokens."""
    bedrock.replies(says(0, "Hello."))
    used = harness.usage(on_bedrock(SONNET).invoke("Hello"))
    assert used["cost"] == pytest.approx(0.0056925)


class Found(BaseModel):
    """What was found."""

    number: int


@pytest.mark.parametrize(
    ("reply", "answer"),
    [
        (called(0, "Found", '{"number": 7}'), Found(number=7)),
        (called(0, "Found", '{"number": "seven"}'), None),
        (says(0, "Seven."), None),
    ],
    ids=["readable", "unreadable", "no call"],
)
def test_nova_gives_structured_outputs(bedrock, reply, answer):
    """An answer that can't be read still gives what the call used."""
    bedrock.replies(reply, stop="tool_use")
    found, used = harness.structured(nova(), Found, [HumanMessage("Which number?")])
    assert found == answer
    assert used["cost"] == pytest.approx(0.000625)
    [(path, _, body)] = bedrock.requests
    assert path.endswith("/converse-stream")
    assert "outputConfig" not in body
    assert body["toolConfig"]["toolChoice"] == {"tool": {"name": "Found"}}
    [tool] = body["toolConfig"]["tools"]
    assert tool["toolSpec"]["inputSchema"]["json"]["required"] == ["number"]


@pytest.mark.parametrize(
    ("status", "name", "error"),
    [
        (429, "ThrottlingException", ModelRateLimitError),
        (429, "ModelNotReadyException", ModelRateLimitError),
        (408, "ModelTimeoutException", ModelTimeoutError),
        (403, "AccessDeniedException", ClientError),
    ],
)
def test_the_dispatcher_can_wait_on_bedrock_s_rate_limits_and_timeouts(
    bedrock, status, name, error
):
    bedrock.refuses(status, name)
    with pytest.raises(error):
        nova(retries=0).invoke("Hello")


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("throttlingException", ModelRateLimitError),
        ("modelStreamErrorException", ClientError),
    ],
)
def test_an_error_partway_through_a_stream_is_the_same_as_one_before_it(
    bedrock, name, error
):
    bedrock.streams(*says(0, "Hel"), failing(name))
    with pytest.raises(error):
        nova(retries=0).invoke("Hello")


@pytest.mark.usefixtures("bedrock")
@pytest.mark.parametrize(
    "error",
    [
        URLLib3ReadTimeoutError(HTTPConnectionPool("bedrock"), "/", "Timed out."),
        ReadTimeoutError(endpoint_url="bedrock"),
        ConnectTimeoutError(endpoint_url="bedrock"),
    ],
    ids=["partway", "before it starts", "connecting"],
)
def test_a_stream_that_goes_quiet_is_a_timeout(monkeypatch, error):
    def quiet(*args, **kwargs):
        yield from ()
        raise error

    monkeypatch.setattr(ChatBedrockConverse, "_stream", quiet)
    with pytest.raises(ModelTimeoutError):
        nova().invoke("Hello")


def test_a_run_is_configured_on_its_thread():
    assert harness.config("thread-1") == {"configurable": {"thread_id": "thread-1"}}


def test_the_saver_is_in_dynamodb_strongly_consistent_and_compressed(monkeypatch):
    """Made without a request: the saver only makes its client."""
    monkeypatch.setenv("DYNAMODB_ENDPOINT", "http://127.0.0.1:8009")
    harness.saver.cache_clear()
    try:
        saver = CHECKPOINTER()
        assert isinstance(saver, DynamoDBSaver)
        assert saver is CHECKPOINTER()
        assert saver.table_name == "undercover_checkpoints"
        assert saver.client.meta.endpoint_url == "http://127.0.0.1:8009"
        # A claim paused on one worker is resumed on another.
        assert saver.repo.consistent_read is True
        # An item can't be over 400 KB.
        assert saver.serializer.enable_compression is True
    finally:
        harness.saver.cache_clear()


def test_claim_runs_that_start_at_once_share_one_saver(monkeypatch):
    """A dispatch starts up to 25 claim runs at once in a fresh process: they all get
    the one saver, made once, never a saver each."""
    made = []

    def slow_saver(**settings):
        made.append(settings)
        time.sleep(0.05)
        return object()

    monkeypatch.setattr(harness, "DynamoDBSaver", slow_saver)
    harness.saver.cache_clear()
    start = threading.Barrier(25)

    def get(_):
        start.wait()
        return CHECKPOINTER()

    try:
        with ThreadPoolExecutor(25) as threads:
            savers = list(threads.map(get, range(25)))
        assert (len(made), len({id(each) for each in savers})) == (1, 1)
    finally:
        harness.saver.cache_clear()
