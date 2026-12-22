import io
import json
from collections.abc import Callable
from typing import Any, NamedTuple

import boto3
import httpx
import pytest
from botocore.awsrequest import AWSResponse, HeadersDict
from botocore.exceptions import (
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)
from botocore.httpsession import URLLib3Session

from api import agent_service
from api.agent_service import NO_ANSWER, NOT_RUNNING, OUT_OF_REACH
from api.tests.records import decide
from api.tests.tokens import DANA, DANAS_TOKEN

RESUME_CLAIM = agent_service.resume_claim
LARGE = "CLM-1003"
ARN = "arn:aws:bedrock-agentcore:eu-west-2:111122223333:runtime/agent-abc"
BUSY = "A dispatch is already running. Try again once it finishes."
ERROR = "The backend is out of reach"


def stand_in(monkeypatch, reply):
    """Stand in for the agent on the laptop: note each request and answer it."""
    received = []

    def handle(request):
        received.append(request)
        return reply(request)

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(
        agent_service,
        "agent",
        lambda: httpx.Client(base_url=agent_service.AGENT_URL, transport=transport),
    )
    return received


def stand_in_runtime(monkeypatch, reply):
    """Stand in for Runtime beneath boto3: note each request it sends and answer it."""
    received = []

    def send(_, request):
        received.append(request)
        return reply(request)

    monkeypatch.setattr(URLLib3Session, "send", send)
    monkeypatch.setattr(boto3, "DEFAULT_SESSION", None)  # It keeps its credentials.
    monkeypatch.setenv("UNDERCOVER_AGENT_RUNTIME", ARN)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-key-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    monkeypatch.setenv("AWS_REGION", "eu-west-2")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    return received


class Raw(io.BytesIO):
    """A response's body as urllib3 gives it to botocore."""

    def stream(self, **_):
        yield self.read()


def answers(body, status=200):
    return lambda _: httpx.Response(status, content=body)


def runtime_answers(body, status=200, headers=None):
    return lambda request: AWSResponse(
        request.url, status, HeadersDict(headers or {}), Raw(body)
    )


def raises(error):
    def reply(_):
        raise error

    return reply


accepts = answers(b'{"accepted": true}')
out_of_reach = raises(httpx.ConnectError("Connection refused"))
refuses = answers(json.dumps({"refused": BUSY}).encode())
times_out = raises(httpx.ReadTimeout("The read timed out"))

ACCEPTED = b'{"accepted": true}'
REFUSED = json.dumps({"refused": BUSY}).encode()
FAILED = json.dumps({"error": ERROR}).encode()
URL = {"endpoint_url": "https://bedrock-agentcore.eu-west-2.amazonaws.com"}
NOT_OURS = [b"", b"<html>", b"[]", b"{}", b'{"accepted": false}', b'{"error": "No"}']
LAPTOP = {
    "refused": (refuses, 409, BUSY),
    "never connected": (out_of_reach, 503, NOT_RUNNING),
    "a connection timeout": (raises(httpx.ConnectTimeout("")), 503, NOT_RUNNING),
    "no free connection": (raises(httpx.PoolTimeout("")), 503, NOT_RUNNING),
    "an error": (answers(FAILED, 500), 502, ERROR),
    "a wrong key": (answers(b'{"error": "Wrong key"}', 401), 502, "Wrong key"),
    "an error that isn't JSON": (answers(b"Bad Gateway", 502), 502, "Bad Gateway"),
    "a timeout": (times_out, 504, NO_ANSWER),
    "cut off": (raises(httpx.RemoteProtocolError("Cut off")), 504, NO_ANSWER),
    **{f"not ours: {b}": (answers(b), 504, NO_ANSWER) for b in NOT_OURS},
}
CLIENT_ERROR = {"x-amzn-ErrorType": "RuntimeClientError"}
SAID = json.dumps({"message": ERROR}).encode()
RUNTIME = {
    "refused": (runtime_answers(REFUSED), 409, BUSY),
    "never connected": (raises(EndpointConnectionError(**URL)), 503, OUT_OF_REACH),
    "a connection timeout": (raises(ConnectTimeoutError(**URL)), 503, OUT_OF_REACH),
    "an error": (runtime_answers(SAID, 424, CLIENT_ERROR), 502, ERROR),
    "a server error": (runtime_answers(SAID, 500, CLIENT_ERROR), 502, ERROR),
    "a timeout": (raises(ReadTimeoutError(**URL)), 504, NO_ANSWER),
    "cut off": (
        runtime_answers(ACCEPTED, headers={"content-length": "99"}),
        504,
        NO_ANSWER,
    ),
    **{f"not ours: {b}": (runtime_answers(b), 504, NO_ANSWER) for b in NOT_OURS},
}


# Each kind of work, as our app asks for it, and the payload the agent gets.
WORK = {
    "a run": (
        lambda: agent_service.work_run("run-1", DANAS_TOKEN),
        {"operation": "work_run", "run_id": "run-1"},
    ),
    "a round": (
        lambda: agent_service.work_round("round-1", DANAS_TOKEN),
        {"operation": "work_round", "round_id": "round-1"},
    ),
    "a round after a review": (
        lambda: agent_service.carry_round_on("round-1", "proposal-1", DANAS_TOKEN),
        {
            "operation": "carry_round_on",
            "round_id": "round-1",
            "proposal_id": "proposal-1",
        },
    ),
    "a claim": (
        lambda: RESUME_CLAIM(LARGE, DANAS_TOKEN),
        {"operation": "resume_claim", "claim_id": LARGE},
    ),
}


class Row(NamedTuple):
    """Something that can happen on a route, and what a handler is told."""

    stand_in: Callable[..., list[Any]]
    reply: Callable[[Any], Any]
    status: int
    detail: str


@pytest.fixture(
    params=[
        pytest.param(Row(stand, *row), id=f"{route}: {name}")
        for route, stand, rows in [
            ("laptop", stand_in, LAPTOP),
            ("Runtime", stand_in_runtime, RUNTIME),
        ]
        for name, row in rows.items()
    ]
)
def row(request):
    return request.param


def start_dispatch(client):
    return client.post("/api/dispatches", json={"concurrency": 5}, headers=DANA)


def latest(client):
    return client.get("/api/dispatches/latest", headers=DANA).json()


def test_a_handler_is_told_what_became_of_a_start(client, monkeypatch, caplog, row):
    received = row.stand_in(monkeypatch, row.reply)
    response = start_dispatch(client)
    detail = response.json()["detail"]
    assert response.status_code == row.status
    assert row.detail in detail
    assert len(received) == 1  # One attempt, with no retries.
    run = latest(client)
    assert (run["status"], run["stopped_because"]) == (
        ("running", None) if row.status == 504 else ("stopped", detail)
    )
    assert len(warnings(caplog)) == 1
    assert DANAS_TOKEN not in caplog.text


def test_whether_the_agent_took_the_work_is_known_only_from_its_answer(
    monkeypatch, row
):
    row.stand_in(monkeypatch, row.reply)
    unknown = row.status == 504
    raised = agent_service.Unknown if unknown else agent_service.NotTaken
    with pytest.raises(raised):
        agent_service.work_run("run-1", DANAS_TOKEN)


def test_the_laptop_route_posts_the_payload_with_the_handlers_token(
    client, monkeypatch
):
    received = stand_in(monkeypatch, accepts)
    response = start_dispatch(client)
    run = latest(client)
    assert (response.status_code, response.json()) == (202, {"run_id": run["run_id"]})
    assert (run["status"], run["concurrency"]) == ("running", 5)
    [request] = received
    assert (request.method, request.url.path) == ("POST", "/invocations")
    assert json.loads(request.content) == {
        "operation": "work_run",
        "run_id": run["run_id"],
    }
    assert request.headers["Authorization"] == f"Bearer {DANAS_TOKEN}"


def test_the_laptop_route_waits_10_seconds_at_port_8080(monkeypatch):
    monkeypatch.delenv("UNDERCOVER_AGENT", raising=False)
    with agent_service.agent() as client:
        assert str(client.base_url) == "http://127.0.0.1:8080"
        assert client.timeout == httpx.Timeout(10)


@pytest.mark.parametrize(("ask", "payload"), WORK.values(), ids=WORK)
def test_the_runtime_route_sends_the_payload_in_a_session_of_its_own_without_the_token(
    monkeypatch, ask, payload
):
    received = stand_in_runtime(monkeypatch, runtime_answers(ACCEPTED))
    for _ in range(2):
        ask()
    sessions = set()
    for request in received:
        assert "/runtimes/arn%3Aaws%3Abedrock-agentcore%3Aeu-west-2" in request.url
        assert json.loads(request.body) == payload
        sent = {name: str(value) for name, value in request.headers.items()}
        assert DANAS_TOKEN not in f"{request.url} {sent} {request.body}"
        sessions.add(sent["X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"])
    assert len(sessions) == 2
    assert all(len(session) >= 33 for session in sessions)


def test_the_runtime_route_makes_one_attempt_of_5_and_20_seconds(monkeypatch):
    stand_in_runtime(monkeypatch, runtime_answers(ACCEPTED))
    made, client = [], boto3.client

    def noted(*args, **kwargs):
        made.append(client(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(boto3, "client", noted)
    agent_service.work_run("run-1", DANAS_TOKEN)
    config = made[0].meta.config
    assert (config.connect_timeout, config.read_timeout) == (5, 20)
    assert config.retries["total_max_attempts"] == 1


def test_on_runtime_with_no_credentials_nothing_is_sent(client, monkeypatch, tmp_path):
    received = stand_in_runtime(monkeypatch, runtime_answers(ACCEPTED))
    monkeypatch.delenv("AWS_ACCESS_KEY_ID")
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    for name in ["AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE"]:
        monkeypatch.setenv(name, str(tmp_path / "none"))
    response = start_dispatch(client)
    assert (response.status_code, response.json()["detail"]) == (503, OUT_OF_REACH)
    assert received == []


def test_with_the_agent_unreachable_the_start_is_a_503(client, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:9")
    response = start_dispatch(client)
    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The agent's service isn't running. Start it with npm run dev."
    )


@pytest.mark.parametrize("concurrency", [0, 26])
def test_a_start_takes_1_to_25_claim_agents_at_once(client, monkeypatch, concurrency):
    received = stand_in(monkeypatch, accepts)
    response = client.post(
        "/api/dispatches", json={"concurrency": concurrency}, headers=DANA
    )
    assert response.status_code == 422
    assert (received, latest(client)) == ([], None)


@pytest.mark.parametrize(("ask", "payload"), WORK.values(), ids=WORK)
def test_each_kind_of_work_sends_its_operation_with_the_token(
    monkeypatch, ask, payload
):
    received = stand_in(monkeypatch, accepts)
    ask()
    [request] = received
    assert json.loads(request.content) == payload
    assert request.headers["Authorization"] == f"Bearer {DANAS_TOKEN}"


def hold_1003(client):
    client.post(f"/api/claims/{LARGE}/start", json={"thread_id": "thread-1"})
    decide(client, LARGE, "approve", 1500.0)


@pytest.fixture
def asked(monkeypatch):
    """Let each sign-off and send back ask the agent to resume its claim."""
    monkeypatch.setattr(agent_service, "resume_claim", RESUME_CLAIM)


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]


ANSWERS = {
    "sign-off": (None, "decided"),
    "send-back": ({"note": "Please check the deductible again."}, "sent_back"),
}


@pytest.mark.usefixtures("asked")
@pytest.mark.parametrize("answer", ANSWERS)
def test_a_handlers_answer_asks_the_agent_to_resume_the_claim(
    client, monkeypatch, caplog, answer
):
    received = stand_in(monkeypatch, accepts)
    hold_1003(client)
    body, status = ANSWERS[answer]
    response = client.post(f"/api/claims/{LARGE}/{answer}", json=body, headers=DANA)
    assert (response.status_code, response.json()["status"]) == (200, status)
    [request] = received
    assert json.loads(request.content)["operation"] == "resume_claim"
    assert request.headers["Authorization"] == f"Bearer {DANAS_TOKEN}"
    assert warnings(caplog) == []


@pytest.mark.usefixtures("asked")
@pytest.mark.parametrize("answer", ANSWERS)
def test_a_handlers_answer_stands_whatever_becomes_of_the_call_to_the_agent(
    client, monkeypatch, caplog, row, answer
):
    row.stand_in(monkeypatch, row.reply)
    hold_1003(client)
    body, expected = ANSWERS[answer]
    response = client.post(f"/api/claims/{LARGE}/{answer}", json=body, headers=DANA)
    assert (response.status_code, response.json()["status"]) == (200, expected)
    assert client.get(f"/api/claims/{LARGE}").json() == response.json()
    assert response.json()["paid_amount"] == (1500.0 if answer == "sign-off" else None)
    [warning] = warnings(caplog)
    assert LARGE in warning
    assert DANAS_TOKEN not in caplog.text
