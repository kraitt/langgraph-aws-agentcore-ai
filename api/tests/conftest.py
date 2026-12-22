import pytest
from fastapi.testclient import TestClient

from api import agent_service, auth, judge, main
from api.main import app
from api.tests import aws, tokens


@pytest.fixture(autouse=True)
def library(monkeypatch):
    """Keep every test on DynamoDB in moto and the prompts' stand-in, and off AWS,
    whatever the environment holds."""
    monkeypatch.delenv("UNDERCOVER_AGENT_RUNTIME", raising=False)
    with aws.offline(monkeypatch) as found:
        yield found


def never_nova(handler, agent, chosen):
    raise RuntimeError("The tests never call Nova")


@pytest.fixture(autouse=True)
def no_judge(monkeypatch):
    """The judge never reaches Nova: each claim is left not graded unless a test
    stands in for its reply."""
    monkeypatch.setattr(judge, "ask", never_nova)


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
def client():
    """A client for the backend on freshly seeded records, with the agent's token."""
    aws.seeded()
    return TestClient(app, headers=tokens.AGENT)


@pytest.fixture
def anonymous(client):
    """A client for the same backend that sends no token."""
    return TestClient(app)
