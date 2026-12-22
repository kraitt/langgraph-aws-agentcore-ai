from types import SimpleNamespace

import httpx
import pytest

from agents.claims_agent import api, direct, identity, improver_api

FINISH = "UNDERCOVER_FINISH_API"


def test_every_request_carries_the_agents_token_as_it_stands_then(monkeypatch):
    """The token is renewed while a long run goes on."""
    sent = []

    def handle(request):
        sent.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"instructions": "Improve it."})

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(
        api, "backend", lambda: httpx.Client(base_url="http://b", transport=transport)
    )
    for token in ["first", "second"]:
        monkeypatch.setattr(identity, "token", lambda now=token: now)
        api.list_claims()
        direct.app("get_claim", {"claim_id": "CLM-1001"})
        improver_api.get_instructions()
    assert sent == ["Bearer first"] * 3 + ["Bearer second"] * 3


@pytest.mark.parametrize(
    ("settings", "address"),
    [
        ({}, "http://localhost:8000"),
        ({"UNDERCOVER_API": "https://app"}, "https://app"),
        ({"UNDERCOVER_API": "https://app", FINISH: "https://finish"}, "https://finish"),
    ],
    ids=["on a laptop", "with one address", "with one of its own"],
)
def test_finishing_a_run_waits_90_seconds_wherever_it_goes(
    monkeypatch, settings, address
):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with api.finisher() as client:
        assert str(client.base_url) == address
        assert client.timeout == httpx.Timeout(90)
    with api.backend() as client:
        assert client.timeout == httpx.Timeout(30)


def test_only_what_waits_for_the_judge_goes_to_the_address_for_it(monkeypatch):
    """A function URL ends in a slash."""
    sent = []

    def handle(request):
        sent.append((str(request.url), request.headers.get("Authorization")))
        return httpx.Response(200, json={})

    def client(**settings):
        return httpx.Client(transport=httpx.MockTransport(handle), **settings)

    monkeypatch.setenv("UNDERCOVER_API", "https://app")
    monkeypatch.setenv(FINISH, "https://finish/")
    monkeypatch.setattr(api, "httpx", SimpleNamespace(Client=client))
    monkeypatch.setattr(identity, "token", lambda: "agents")
    api.get_run("run-1")
    api.judge_claim("CLM-1001-E1")
    api.finish_run("run-1")
    api.stop_run("run-1", "Spent")
    assert sent == [
        ("https://app/api/runs/run-1", "Bearer agents"),
        ("https://finish/api/claims/CLM-1001-E1/judging", "Bearer agents"),
        ("https://finish/api/runs/run-1/finish", "Bearer agents"),
        ("https://app/api/runs/run-1/stop", "Bearer agents"),
    ]
