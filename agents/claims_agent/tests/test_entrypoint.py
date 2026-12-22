import functools
import threading
import time

import pytest
from bedrock_agentcore.runtime.context import RequestContext
from starlette.exceptions import HTTPException

from agents.claims_agent import (
    api,
    claim_agent,
    dispatcher,
    entrypoint,
    harness,
    heartbeat,
    improver,
    main,
    operations,
    ready,
)
from agents.claims_agent.tests.asking import (
    ACCEPTED,
    ask,
    ping,
    post,
    refusal,
    until_done,
)
from agents.claims_agent.tests.stubs import approve, stub
from agents.claims_agent.tests.test_claim_agent import saved
from api import store
from api.tests import records
from api.tests.test_going import get_round, get_run, last_heard, waiting_round
from api.tests.tokens import AGENT, DANA, DANAS_TOKEN, OTHER_KEY, bearer, token

pytestmark = pytest.mark.usefixtures("client")

APPROVE_1003 = approve(
    "CLM-1003",
    3750.0,
    "The emergency treatment is covered, less the deductible.",
    "Section 7, Emergency Medical",
)
RUN = {"operation": "work_run", "run_id": "run-1"}
HEALTH = {"operation": "health"}
DOWN = "RuntimeError: The model is unavailable"


def test_a_claim_signed_off_is_resumed_and_remembered_without_paying(
    client, monkeypatch, memory
):
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    paid = client.post("/api/claims/CLM-1003/sign-off", headers=DANA).json()
    assert (paid["status"], paid["paid_amount"]) == ("decided", 3750.0)

    request = api.request

    def never_paid(method, path, body=None):
        assert not path.endswith("/payment"), "A claim signed off is already paid"
        return request(method, path, body)

    monkeypatch.setattr(api, "request", never_paid)
    assert memory.events == []
    assert ask("resume_claim", claim_id="CLM-1003") == ACCEPTED
    until_done()
    assert client.get("/api/claims/CLM-1003").json() == paid
    assert saved(paid).next == ()
    assert len(memory.events) == 2
    steps = client.get("/api/claims/CLM-1003/steps", headers=DANA).json()
    assert [(step["kind"], step["name"]) for step in steps[-2:]] == [
        ("message", "sign_off"),
        ("memory_save", "memory"),
    ]
    assert steps[-2]["content"].startswith("Signed off by Dana Whitfield at ")
    assert "pay_claim" not in {step["name"] for step in steps}


@pytest.mark.usefixtures("on_dynamodb")
def test_a_claim_paused_in_dynamodb_is_resumed_by_a_fresh_saver(client):
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    thread_id = client.get("/api/claims/CLM-1003").json()["thread_id"]
    assert harness.paused(thread_id)
    assert store.scan("checkpoints")

    first = harness.checkpointer()
    harness.saver.cache_clear()
    assert harness.checkpointer() is not first
    paid = client.post("/api/claims/CLM-1003/sign-off", headers=DANA).json()
    assert ask("resume_claim", claim_id="CLM-1003") == ACCEPTED
    until_done()
    assert not harness.paused(thread_id)
    assert saved(paid).next == ()
    assert client.get("/api/claims/CLM-1003").json()["paid_amount"] == 3750.0


def test_only_a_paused_claim_that_a_handler_has_answered_is_resumed(client):
    isnt_paused = refusal("Claim CLM-1001 isn't paused.")
    assert ask("resume_claim", claim_id="CLM-1001") == isnt_paused

    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    before = client.get("/api/claims/CLM-1003/steps", headers=DANA).json()
    waiting = refusal("Claim CLM-1003 is still waiting for a handler.")
    assert ask("resume_claim", claim_id="CLM-1003") == waiting
    assert client.get("/api/claims/CLM-1003/steps", headers=DANA).json() == before

    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    assert ask("resume_claim", claim_id="CLM-1003") == ACCEPTED
    until_done()
    isnt_paused = refusal("Claim CLM-1003 isn't paused.")
    assert ask("resume_claim", claim_id="CLM-1003") == isnt_paused


class Held:
    """Stands in for a piece of work: notes each call and holds it until released."""

    def __init__(self):
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()

    def __call__(self, *args):
        self.calls.append(args)
        self.started.set()
        self.release.wait(5)
        return []

    def finish(self):
        self.release.set()
        until_done()
        self.release.clear()


@pytest.fixture
def working(client, monkeypatch):
    """Dispatch run-1, with a stand-in for the agent's work on it."""
    records.dispatch("run-1")
    held = Held()
    monkeypatch.setattr(dispatcher, "work", held)
    yield held
    held.finish()


def test_a_run_is_accepted_at_once_and_worked_by_its_id(working):
    assert ask("work_run", run_id="run-1") == ACCEPTED
    assert working.started.wait(5)
    assert working.calls == [("run-1",)]


def test_the_agent_keeps_no_rule_of_its_own_on_what_goes_at_once(working):
    records.dispatch("run-2")
    for run_id in ["run-1", "run-2"]:
        assert ask("work_run", run_id=run_id) == ACCEPTED


@pytest.mark.parametrize("ended", ["finish", "stop"])
def test_a_run_that_isnt_running_is_refused(client, working, ended):
    body = {"reason": "The agent stopped answering"} if ended == "stop" else None
    client.post(f"/api/runs/run-1/{ended}", json=body)
    status = "finished" if ended == "finish" else "stopped"
    assert ask("work_run", run_id="run-1") == refusal(f"Run run-1 is {status}.")
    assert working.calls == []


def test_a_round_that_isnt_open_or_has_no_review_of_the_proposal_is_refused(client):
    proposal = waiting_round(client)["proposal"]["proposal_id"]
    carry_on = {"round_id": "round-1", "proposal_id": proposal}
    no_review = refusal("Round 1 has no review of that proposal.")
    assert ask("carry_round_on", **carry_on) == no_review

    client.post("/api/rounds/round-1/stop", headers=DANA)
    stopped = refusal("Round 1 is stopped.")
    assert ask("work_round", round_id="round-1") == stopped
    assert ask("carry_round_on", **carry_on) == stopped


@pytest.mark.parametrize("kind", ["dispatch", "evaluation"])
def test_a_resume_is_taken_beside_a_run(client, working, kind):
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    run_id = "run-1" if kind == "dispatch" else "eval-1"
    if kind == "evaluation":
        records.evaluation(run_id)
    assert ask("work_run", run_id=run_id) == ACCEPTED
    assert ask("resume_claim", claim_id="CLM-1003") == ACCEPTED


def test_the_ping_is_busy_while_work_is_going_and_healthy_once_it_finishes(working):
    ask("work_run", run_id="run-1")
    assert ping() == "HealthyBusy"
    working.finish()
    assert ping() == "Healthy"


def fails(*_):
    raise RuntimeError("The model is unavailable")


def test_a_run_that_fails_stops_only_itself(client, monkeypatch, working, caplog):
    records.dispatch("run-2")
    records.open_round()
    monkeypatch.setattr(dispatcher, "work", fails)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert ping() == "Healthy"
    assert "The model is unavailable" in caplog.text
    run = get_run(client)
    assert (run["status"], run["stopped_because"]) == ("stopped", DOWN)
    assert get_run(client, "run-2")["status"] == "running"
    assert get_round(client)["status"] == "working"


@pytest.mark.parametrize("operation", ["work_round", "carry_round_on"])
def test_a_round_that_fails_stops_with_its_evaluation_alone(
    client, monkeypatch, operation
):
    payload = {"round_id": "round-1"}
    if operation == "carry_round_on":
        waiting_round(client)
        payload["proposal_id"] = records.review("round-1", "approve")
    else:
        records.open_round()
    records.evaluation("eval-1", round_id="round-1")
    records.open_round("round-2")
    records.dispatch()
    monkeypatch.setattr(improver, "start", fails)
    monkeypatch.setattr(improver, "carry_on", fails)
    assert ask(operation, **payload) == ACCEPTED
    until_done()
    found, run = get_round(client), get_run(client, "eval-1")
    for stopped in [found, run]:
        assert (stopped["status"], stopped["stopped_because"]) == ("stopped", DOWN)
    assert get_round(client, "round-2")["status"] == "working"
    assert get_run(client)["status"] == "running"


@pytest.mark.parametrize("what", ["run", "round"])
def test_work_tells_the_app_that_its_still_going(client, monkeypatch, working, what):
    monkeypatch.setattr(improver, "start", working)
    quickly = functools.partial(heartbeat.telling, every=0.01)
    monkeypatch.setattr(operations, "telling", quickly)
    table = f"{what}s"
    key = f"{what}-1"
    if what == "round":
        records.open_round()
    last_heard(table, key, 60)

    def heard():
        return store.found(table, what, **{f"{what}_id": key})["heard_at"]

    before = heard()
    assert ask(f"work_{what}", **{f"{what}_id": key}) == ACCEPTED
    deadline = time.monotonic() + 5
    while heard() == before:
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize(
    ("payload", "wrong"),
    [
        ({"operation": "sing"}, "sing"),
        ({}, "operation"),
        ({"operation": "start_dispatch", "concurrency": 3}, "start_dispatch"),
        ({"operation": "work_run"}, "run_id"),
        ({"operation": "work_run", "run_id": 1}, "run_id"),
        ({**RUN, "agents": 3}, "agents"),
        ({"operation": "resume_claim"}, "claim_id"),
        ({"operation": "work_round"}, "round_id"),
        ({"operation": "carry_round_on", "round_id": "round-1"}, "proposal_id"),
        ({**HEALTH, "please": True}, "please"),
        (["work_run"], "object"),
        ("health", "object"),
        (3, "object"),
    ],
)
def test_a_payload_that_isnt_right_is_a_400_that_says_whats_wrong(
    working, payload, wrong
):
    status, answer = post(payload, DANA)
    assert status == 400
    assert wrong in answer["error"]
    assert (working.calls, ping()) == ([], "Healthy")


NO_HANDLER = {
    "no token": {},
    "not a token": bearer("not-a-token"),
    "signed by another key": bearer(token(key=OTHER_KEY)),
    "an empty token": {"Authorization": "Bearer"},
    "the token in another scheme": {"Authorization": f"Basic {DANAS_TOKEN}"},
    "the agent's own": AGENT,
}


@pytest.mark.parametrize("headers", NO_HANDLER.values(), ids=NO_HANDLER)
def test_off_runtime_a_request_without_a_handlers_token_is_a_401(working, headers):
    said = "Only our app may ask the agent for work, with a handler's sign-in."
    assert post(RUN, headers) == (401, {"error": said})
    assert working.calls == []
    assert post(HEALTH, headers) == (200, {"healthy": True})


def test_off_runtime_a_request_with_no_headers_at_all_is_a_401():
    none = RequestContext(session_id=None, request_headers=None, request=None)
    with pytest.raises(HTTPException) as raised:
        entrypoint.invoke(RUN, none)
    assert raised.value.status_code == 401
    assert entrypoint.invoke(HEALTH, none) == {"healthy": True}


@pytest.mark.usefixtures("on_runtime")
def test_on_runtime_a_request_without_a_token_is_let_through(working):
    assert post(HEALTH, {}) == (200, {"healthy": True})
    assert post(RUN, {}) == ACCEPTED
    assert working.started.wait(5)


@pytest.mark.parametrize("value", ["", "false", "True", "1"])
def test_only_true_says_the_agent_is_on_runtime(working, monkeypatch, value):
    monkeypatch.setenv(ready.ON_RUNTIME, value)
    said = "Only our app may ask the agent for work, with a handler's sign-in."
    assert post(RUN, {}) == (401, {"error": said})
    assert working.calls == []


def test_with_the_app_out_of_reach_the_agent_takes_no_work(working, monkeypatch):
    def out_of_reach():
        raise RuntimeError("The app is out of reach")

    monkeypatch.setattr(api, "backend", out_of_reach)
    assert post(RUN, DANA) == (500, {"error": "The app is out of reach"})
    assert working.calls == []


def test_runtime_starts_this_app():
    assert main.app is entrypoint.app
