"""The agent's own sign-in, with the pool on moto and a stand-in token endpoint."""

import base64
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from urllib.parse import parse_qs

import boto3
import httpx
import pytest
from botocore.exceptions import ClientError
from moto.cognitoidp.models import cognitoidp_backends
from moto.core.models import DEFAULT_ACCOUNT_ID

from agents.claims_agent import identity
from cognito import create_user_pool


class TokenEndpoint:
    """Stands in for Cognito's token endpoint: notes each request, and gives a token of
    its own for an hour each time, or the answer it's given."""

    def __init__(self):
        self.requests = []
        self.answer = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.answer:
            return self.answer
        token = {"access_token": f"token-{len(self.requests)}", "expires_in": 3600}
        return httpx.Response(200, json=token)


@pytest.fixture
def pool(monkeypatch, capsys):
    """The pool create_user_pool makes, in the settings, and its agent's client."""
    create_user_pool.main(["--password", "the-tests-own-password"])
    printed = capsys.readouterr().out.splitlines()
    made = dict(line.split("=") for line in printed if "=" in line)
    for name, value in made.items():
        monkeypatch.setenv(name, value)
    return boto3.client("cognito-idp").describe_user_pool_client(
        UserPoolId=made["COGNITO_USER_POOL_ID"],
        ClientId=made["UNDERCOVER_AGENT_CLIENT_ID"],
    )["UserPoolClient"]


@pytest.fixture
def endpoint(monkeypatch):
    """The token endpoint's stand-in, for an agent that has no token yet, in place of
    the token every other test has."""
    stand_in = TokenEndpoint()
    monkeypatch.setattr(identity, "kept", identity.Kept())
    transport = httpx.MockTransport(stand_in)
    monkeypatch.setattr(identity, "client", lambda: httpx.Client(transport=transport))
    return stand_in


@pytest.fixture
def clock(monkeypatch):
    """The time by the agent's clock, which a test moves on."""
    now = SimpleNamespace(minutes=0)
    started = time.time()
    told = SimpleNamespace(time=lambda: started + now.minutes * 60)
    monkeypatch.setattr(identity, "time", told)
    return now


def basic(client_id: str, secret: str) -> str:
    return f"Basic {base64.b64encode(f'{client_id}:{secret}'.encode()).decode()}"


def test_it_asks_cognito_as_the_agents_client(pool, endpoint):
    assert identity.token() == "token-1"
    request = endpoint.requests[0]
    domain = boto3.client("cognito-idp").describe_user_pool(
        UserPoolId=pool["UserPoolId"]
    )["UserPool"]["Domain"]
    assert request.method == "POST"
    assert str(request.url) == (
        f"https://{domain}.auth.eu-west-2.amazoncognito.com/oauth2/token"
    )
    given = request.headers["Authorization"]
    assert given == basic(pool["ClientId"], pool["ClientSecret"])
    assert parse_qs(request.content.decode()) == {
        "grant_type": ["client_credentials"],
        "scope": pool["AllowedOAuthScopes"],
    }


@pytest.mark.usefixtures("pool")
def test_a_token_is_used_until_five_minutes_before_it_ends(endpoint, clock):
    assert identity.token() == "token-1"
    clock.minutes = 54
    assert identity.token() == "token-1"
    clock.minutes = 56
    assert identity.token() == "token-2"
    assert len(endpoint.requests) == 2


def test_a_renewal_picks_up_a_changed_secret(pool, endpoint, clock):
    changed = "set-since-the-last-token"
    identity.token()
    backend = cognitoidp_backends[DEFAULT_ACCOUNT_ID]["eu-west-2"]
    kept = backend.user_pools[pool["UserPoolId"]].clients[pool["ClientId"]]
    kept.secret = changed
    clock.minutes = 56
    identity.token()
    given = endpoint.requests[1].headers["Authorization"]
    assert given == basic(pool["ClientId"], changed)


@pytest.mark.usefixtures("pool")
def test_25_threads_at_once_ask_for_one_token(endpoint):
    together = threading.Barrier(25)

    def ask(_: int) -> str:
        together.wait()
        return identity.token()

    with ThreadPoolExecutor(25) as threads:
        assert set(threads.map(ask, range(25))) == {"token-1"}
    assert len(endpoint.requests) == 1


def test_a_refusal_says_why_without_the_secret(pool, endpoint):
    endpoint.answer = httpx.Response(400, json={"error": "invalid_client"})
    with pytest.raises(identity.SignInFailed, match="invalid_client") as refused:
        identity.token()
    secret = pool["ClientSecret"]
    assert secret not in str(refused.value)
    assert basic(pool["ClientId"], secret) not in str(refused.value)
    endpoint.answer = None
    assert identity.token() == "token-2"


@pytest.mark.usefixtures("pool")
def test_an_agent_that_cant_read_its_client_says_so_in_awss_words(
    endpoint, monkeypatch
):
    monkeypatch.setenv("UNDERCOVER_AGENT_CLIENT_ID", "someone-elses-client")
    with pytest.raises(ClientError, match="DescribeUserPoolClient"):
        identity.token()
    assert endpoint.requests == []


def test_the_client_is_read_in_the_pools_own_region(monkeypatch):
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "eu-west-2_AbC123")
    assert identity.token_url() == (
        "https://undercover-abc123.auth.eu-west-2.amazoncognito.com/oauth2/token"
    )
    assert identity.cognito().meta.region_name == "eu-west-2"
