"""The Copilot's harness: Nova on Bedrock and what a reply costs, and its saver."""

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError
from langchain_aws import ChatBedrockConverse
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.messages import AIMessage
from langgraph_checkpoint_aws import DynamoDBSaver

from agents.copilot_agent import harness, model
from agents.copilot_agent.tests.bedrock import calls, failing, says
from api import db

CHECKPOINTER = harness.checkpointer  # The real one, before any test stands in for it.


def weather(city: str) -> str:
    """Get the weather in a city."""
    return f"Sunny in {city}"


def test_the_copilots_model_is_nova_on_converse_stream_with_one_client(bedrock):
    bedrock.replies(says(0, "Hel", "lo."))
    llm = model.model()
    assert llm is model.model()
    assert llm.invoke("Hello").text == "Hello."
    [(path, _, body)] = bedrock.requests
    assert path == "/model/global.amazon.nova-2-lite-v1%3A0/converse-stream"
    assert body["inferenceConfig"] == {"maxTokens": 8000}
    assert "additionalModelRequestFields" not in body
    assert "guardrailConfig" not in body  # Until its settings are there.


@pytest.mark.usefixtures("bedrock")
def test_the_models_client_has_its_timeout_and_retries():
    settings = harness.nova().client.meta.config
    assert settings.read_timeout == settings.connect_timeout == 120
    assert settings.retries["total_max_attempts"] == 4


@pytest.mark.parametrize(
    ("settings", "cities"),
    [({"parallel_tool_calls": False}, ["Rome"]), ({}, ["Rome", "Oslo"])],
    ids=["off", "on"],
)
def test_with_parallel_tool_calls_off_a_reply_has_its_first_call_only(
    bedrock, settings, cities
):
    bedrock.replies(calls(0, "Rome"), calls(1, "Oslo"), stop="tool_use")
    reply = harness.nova().bind_tools([weather], **settings).invoke("Weather?")
    assert [call["args"]["city"] for call in reply.tool_calls] == cities


def test_a_replys_cost_is_its_tokens_at_bedrocks_prices(bedrock):
    """500 fresh at $0.30, 500 written to the cache at $0.30, 1,000 read from it at
    $0.075 and 100 out at $2.50, each a million tokens."""
    bedrock.replies(says(0, "Hello."))
    assert harness.cost(harness.nova().invoke("Hello")) == pytest.approx(0.000625)
    assert harness.cost(AIMessage("Hello.")) == 0.0


def test_novas_prices_are_the_ones_our_records_show():
    [found] = [m for m in db.load("models.json") if m["model"] == harness.NOVA]
    assert found["input_price"] == harness.NOVA_PRICES["input"]
    assert found["output_price"] == harness.NOVA_PRICES["output"]


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("throttlingException", ModelRateLimitError),
        ("modelStreamErrorException", ClientError),
    ],
)
def test_bedrocks_rate_limits_are_langchains(bedrock, name, error):
    bedrock.streams(*says(0, "Hel"), failing(name))
    with pytest.raises(error):
        harness.nova().invoke("Hello")


@pytest.mark.usefixtures("bedrock")
def test_a_stream_that_goes_quiet_is_a_timeout(monkeypatch):
    def quiet(*args, **kwargs):
        yield from ()
        raise ReadTimeoutError(endpoint_url="bedrock")

    monkeypatch.setattr(ChatBedrockConverse, "_stream", quiet)
    with pytest.raises(ModelTimeoutError):
        harness.nova().invoke("Hello")


def test_the_saver_is_one_in_dynamodb_strongly_consistent_and_compressed(monkeypatch):
    """Made without a request: the saver only makes its client."""
    monkeypatch.setenv("DYNAMODB_ENDPOINT", "http://127.0.0.1:8009")
    harness.saver.cache_clear()
    try:
        saver = CHECKPOINTER()
        assert isinstance(saver, DynamoDBSaver)
        assert saver is CHECKPOINTER()
        assert saver.table_name == "undercover_checkpoints"
        assert saver.client.meta.endpoint_url == "http://127.0.0.1:8009"
        assert saver.repo.consistent_read is True
        assert saver.serializer.enable_compression is True
    finally:
        harness.saver.cache_clear()
