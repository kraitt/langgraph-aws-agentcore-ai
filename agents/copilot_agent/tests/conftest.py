"""The Copilot's fixtures: they keep every test offline, on fake AWS and the tests' own
sign-ins, and stand in for the services the Copilot uses."""

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from agents.claims_agent import api as claims_api
from agents.copilot_agent import api, harness, mcp_client, ready
from agents.copilot_agent.tests import bedrock as bedrock_stand_in
from agents.copilot_agent.tests.stand_in import context_client
from api import agent_service, auth, copilot_service, judge, main
from api.main import app
from api.tests import tokens
from api.tests.aws import offline as on_moto
from api.tests.aws import seeded

CHECKPOINTER = harness.checkpointer  # The real one, before any test stands in for it.


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Keep every test on moto and off Runtime, whatever the environment holds."""
    for name in [
        "UNDERCOVER_ON_RUNTIME",
        "UNDERCOVER_API",
        "UNDERCOVER_FINISH_API",
        "UNDERCOVER_CONTEXT",
        "UNDERCOVER_GATEWAY_URL",
        "UNDERCOVER_CLAIMS_MEMORY_ID",
        "UNDERCOVER_AGENT_RUNTIME",
        "UNDERCOVER_COPILOT",
        "UNDERCOVER_COPILOT_RUNTIME",
        "UNDERCOVER_COPILOT_MEMORY_ID",
        "UNDERCOVER_COPILOT_GUARDRAIL_ID",
        "UNDERCOVER_COPILOT_GUARDRAIL_VERSION",
    ]:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    """AWS credentials of the tests' own, never the AWS CLI's, and DynamoDB in moto."""
    with on_moto(monkeypatch):
        yield


@pytest.fixture(autouse=True)
def saver(monkeypatch):
    """LangGraph's saver in memory stands in for DynamoDB's: a fresh one for each test,
    which every graph in it shares, as they share the process's one saver."""
    in_memory = InMemorySaver()
    monkeypatch.setattr(harness, "checkpointer", lambda: in_memory)
    return in_memory


@pytest.fixture
def on_dynamodb(client, monkeypatch):
    """The real saver, in undercover_checkpoints on moto, in place of the one in
    memory."""
    harness.saver.cache_clear()
    monkeypatch.setattr(harness, "checkpointer", CHECKPOINTER)
    yield
    harness.saver.cache_clear()


@pytest.fixture
def on_runtime(monkeypatch):
    """The Copilot on Runtime, as its deployment says."""
    monkeypatch.setenv(ready.ON_RUNTIME, "true")


def never_nova(handler, agent, chosen):
    raise RuntimeError("The tests never call Nova")


@pytest.fixture(autouse=True)
def no_judge(monkeypatch):
    """The judge never reaches Nova: each claim is left not graded unless a test
    stands in for its reply."""
    monkeypatch.setattr(judge, "ask", never_nova)


class SignedIn:
    """The claims agent's sign-in, with a token of the tests' own that never ends."""

    token = tokens.AGENTS_TOKEN
    ends = float("inf")


@pytest.fixture(autouse=True)
def agent_sign_in(monkeypatch):
    """The claims agent, which some tests play, has a token already, so it never asks
    Cognito for one."""
    monkeypatch.setenv("UNDERCOVER_AGENT_CLIENT_ID", tokens.AGENT_CLIENT_ID)
    monkeypatch.setattr("agents.claims_agent.identity.kept", SignedIn())


@pytest.fixture(autouse=True)
def user_pool(monkeypatch):
    """Check tokens against the tests' own user pool and key, never Cognito's."""
    monkeypatch.setenv("COGNITO_USER_POOL_ID", tokens.POOL_ID)
    monkeypatch.setenv("COGNITO_CLIENT_ID", tokens.CLIENT_ID)
    monkeypatch.delenv("COGNITO_ENDPOINT", raising=False)
    monkeypatch.setattr(auth, "keys", tokens.Keys)


@pytest.fixture(autouse=True)
def agent_calls(monkeypatch):
    """Record each call to the agent's service after a sign-off, with the claim's
    status then, in place of making it."""
    calls = []
    monkeypatch.setattr(
        agent_service,
        "resume_claim",
        lambda claim_id, sign_in: calls.append(
            (claim_id, main.get_claim(claim_id).status)
        ),
    )
    return calls


@pytest.fixture(autouse=True)
def copilot_calls(monkeypatch):
    """Record each payload the app sends the Copilot, in place of sending it, as if
    the Copilot took it."""
    sent = []

    def send(operation, conversation_id, **inputs):
        sent.append({"operation": operation, "conversation_id": conversation_id})
        sent[-1].update(inputs)

    monkeypatch.setattr(copilot_service, "send", send)
    return sent


@pytest.fixture
def client(monkeypatch):
    """The backend on freshly seeded records, which the Copilot calls with the
    handler's sign-in, and the claims agent, where a test plays it, with its own."""
    seeded()
    monkeypatch.setattr(claims_api, "backend", lambda: TestClient(app))
    monkeypatch.setattr(claims_api, "finisher", lambda: TestClient(app))
    monkeypatch.setattr(api, "backend", lambda: TestClient(app))
    return TestClient(app, headers=tokens.AGENT)


@pytest.fixture
def bedrock(monkeypatch):
    """A stand-in for Bedrock's ConverseStream API, which the model's client calls."""
    yield from bedrock_stand_in.serve(monkeypatch)


@pytest.fixture(autouse=True)
def context_layer(monkeypatch):
    """The context layer answers in process, at whatever address the Copilot has."""
    monkeypatch.setattr(mcp_client, "client", context_client)
