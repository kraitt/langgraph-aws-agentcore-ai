"""The claims agent's fixtures: they keep every test offline, on fake AWS and the tests'
own sign-ins, and stand in for the services the agent uses."""

import boto3
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from agents.claims_agent import (
    api,
    claim_agent,
    harness,
    mcp_client,
    ready,
    screening,
)
from agents.claims_agent.tests import bedrock as bedrock_stand_in
from agents.claims_agent.tests.stand_in import Memory, context_client
from agents.claims_agent.tests.stubs import endless, screened
from api import agent_service, auth, judge, main
from api.main import app
from api.tests import records, tokens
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


@pytest.fixture(autouse=True)
def a_new_process():
    """The agent isn't ready yet, as in a process of its own."""
    ready.prepare.cache_clear()


@pytest.fixture
def on_runtime(monkeypatch):
    """The agent on Runtime, as its deployment says."""
    monkeypatch.setenv(ready.ON_RUNTIME, "true")


def never_nova(handler, agent, chosen):
    raise RuntimeError("The tests never call Nova")


@pytest.fixture(autouse=True)
def no_judge(monkeypatch):
    """The judge never reaches Nova: each claim is left not graded unless a test
    stands in for its reply."""
    monkeypatch.setattr(judge, "ask", never_nova)


class SignedIn:
    """The agent's sign-in, with a token of the tests' own that never ends."""

    token = tokens.AGENTS_TOKEN
    ends = float("inf")


@pytest.fixture(autouse=True)
def agent_sign_in(monkeypatch):
    """The agent has a token already, so it never asks Cognito for one."""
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


@pytest.fixture
def client(monkeypatch):
    """The backend on freshly seeded records, which the agent calls with its token."""
    seeded()
    monkeypatch.setattr(api, "backend", lambda: TestClient(app))
    monkeypatch.setattr(api, "finisher", lambda: TestClient(app))
    return TestClient(app, headers=tokens.AGENT)


@pytest.fixture
def runs(client):
    """Dispatches run-1 and run-2 on version 1, for tests that work claims in them."""
    for run_id in ["run-1", "run-2"]:
        records.dispatch(run_id)


@pytest.fixture
def before_the_pause(monkeypatch):
    """Have something happen once, in the moment before a pause is saved."""
    pending = claim_agent.ClaimWork.pending

    def set_up(happens):
        happened = []

        def wrapped(work):
            if not happened:
                happened.append(True)
                happens()
            return pending(work)

        monkeypatch.setattr(claim_agent.ClaimWork, "pending", wrapped)

    return set_up


@pytest.fixture
def bedrock(monkeypatch):
    """A stand-in for Bedrock's ConverseStream API, which every model client calls."""
    yield from bedrock_stand_in.serve(monkeypatch)


@pytest.fixture(autouse=True)
def nothing_found(monkeypatch):
    """The security check passes every claim, unless a test gives it a model."""
    monkeypatch.setattr(screening, "model", lambda: endless(screened(False)))


@pytest.fixture(autouse=True)
def context_layer(monkeypatch):
    """The context layer answers in process, at whatever address the agent has."""
    monkeypatch.setattr(mcp_client, "client", context_client)


@pytest.fixture
def memory(client, monkeypatch):
    """The stand-in memory, which the agent has from here on."""
    stand_in = Memory()
    monkeypatch.setattr(boto3, "client", lambda service, **_: stand_in)
    monkeypatch.setenv("UNDERCOVER_CLAIMS_MEMORY_ID", "memory-1")
    harness.agentcore.cache_clear()
    yield stand_in
    harness.agentcore.cache_clear()
