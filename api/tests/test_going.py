"""One piece of the agent's work at a time: what's refused, what went quiet, and what's
undone when the agent doesn't take it."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import combinations_with_replacement
from operator import itemgetter
from threading import Barrier

import pytest

from api import store
from api.tests import records
from api.tests.test_agent_service import (
    BUSY,
    NO_ANSWER,
    NOT_RUNNING,
    accepts,
    out_of_reach,
    refuses,
    stand_in,
    times_out,
)
from api.tests.test_at_once import at_once
from api.tests.tokens import DANA

A_DISPATCH = "A dispatch is already running. Try again once it finishes."
AN_EVALUATION = "An evaluation is already running. Try again once it finishes."
IMPROVING = "The improver is working on round 1. Try again once it pauses or finishes."
QUIET = "The agent stopped answering"
STARTS = {
    "dispatch": ("/api/dispatches", {"concurrency": 3}),
    "evaluation": (
        "/api/evaluations",
        {"eval_set": "held_out", "tiny": True, "concurrency": 5},
    ),
    "round": ("/api/rounds", None),
}
GOING = {
    "dispatch": (records.dispatch, A_DISPATCH),
    "evaluation": (records.evaluation, AN_EVALUATION),
    "round": (records.open_round, IMPROVING),
}
OPERATIONS = {"dispatch": "work_run", "evaluation": "work_run", "round": "work_round"}
CHANGE = {
    "instructions": "Read the policy first.",
    "model": "anthropic.claude-opus-4-6-v1",
    "reasoning_effort": "low",
    "reason": "Fewer misses.",
}
# As a round keeps it: the text is the prompt's draft in Bedrock.
RECORDED = {k: v for k, v in CHANGE.items() if k != "instructions"}


@pytest.fixture
def agent(client, monkeypatch):
    """The agent, which takes whatever it's asked; what it was asked."""
    return stand_in(monkeypatch, accepts)


def start(client, what):
    path, body = STARTS[what]
    return client.post(path, json=body, headers=DANA)


def payloads(received):
    return [json.loads(request.content) for request in received]


def rows(table):
    found = sorted(store.scan(table), key=itemgetter("number"))
    return [store.filled(item, ["stopped_because"]) for item in found]


def last_heard(table, key, minutes):
    """The app last heard from a run or a round this many minutes ago."""
    at = datetime.now(UTC) - timedelta(minutes=minutes)
    found = store.found(
        table, table, **{"run_id" if table == "runs" else "round_id": key}
    )
    store.put(table, {**found, "heard_at": at.isoformat(timespec="seconds")})


def get_run(client, run_id="run-1"):
    return client.get(f"/api/runs/{run_id}").json()


def get_round(client, round_id="round-1"):
    return client.get(f"/api/rounds/{round_id}").json()


def waiting_round(client, round_id="round-1"):
    """A round with a change waiting for a handler."""
    records.open_round(round_id)
    return client.post(
        f"/api/improver/rounds/{round_id}/proposal",
        json={"tool": "propose_change", "args": CHANGE},
    ).json()


def review(client, decision="approval", round_id="round-1"):
    body = {"reason": "Too broad."} if decision == "rejection" else None
    return client.post(f"/api/rounds/{round_id}/{decision}", json=body, headers=DANA)


def refusal(response):
    return response.status_code, response.json()["detail"]


@pytest.mark.parametrize("what", STARTS)
def test_a_start_sends_the_agent_the_handlers_token(client, agent, what):
    assert start(client, what).status_code == 202
    assert [r.headers["Authorization"] for r in agent] == [DANA["Authorization"]]


@pytest.mark.parametrize("decision", ["approval", "rejection"])
def test_a_review_sends_the_agent_the_handlers_token(client, agent, decision):
    waiting_round(client)
    assert review(client, decision).status_code == 200
    assert [r.headers["Authorization"] for r in agent] == [DANA["Authorization"]]


@pytest.mark.parametrize("what", STARTS)
@pytest.mark.parametrize("going", GOING)
def test_a_start_is_refused_while_something_is_going(client, agent, what, going):
    begin, reason = GOING[going]
    begin()
    assert refusal(start(client, what)) == (409, reason)
    assert agent == []
    assert len(rows("runs")) + len(rows("rounds")) == 1


def choose_model(client):
    body = {"model": "deepseek.v3.2", "reasoning_effort": "default"}
    return client.put("/api/configuration/model", json=body, headers=DANA)


@pytest.mark.parametrize("going", GOING)
def test_the_model_stays_while_something_is_going(client, going):
    begin, reason = GOING[going]
    begin()
    assert refusal(choose_model(client)) == (409, reason)
    assert len(store.scan("configurations")) == 1


def test_the_model_stays_while_a_round_waits_for_a_handler(client):
    """The round's own version could otherwise replace the handler's choice."""
    waiting_round(client)
    assert refusal(choose_model(client)) == (
        409,
        "Round 1 is still open. Finish or stop it, then choose the model.",
    )
    assert len(store.scan("configurations")) == 1


@pytest.mark.parametrize("going", ["dispatch", "evaluation"])
def test_a_review_is_refused_while_something_is_going(client, agent, going):
    before = waiting_round(client)
    begin, reason = GOING[going]
    begin()
    assert refusal(review(client)) == (409, reason)
    assert (get_round(client), agent) == (before, [])


@pytest.mark.parametrize("what", ["dispatch", "evaluation"])
def test_a_start_goes_ahead_while_a_round_waits_for_a_handler(client, agent, what):
    waiting_round(client)
    assert start(client, what).status_code == 202
    assert get_round(client)["status"] == "waiting"


def test_only_one_round_is_open(client, agent):
    waiting_round(client)
    assert refusal(start(client, "round")) == (409, "Round 1 is still open")


@pytest.mark.parametrize("what", STARTS)
def test_the_app_records_a_start_and_the_agent_gets_its_id(client, agent, what):
    response = start(client, what)
    table, key = ("rounds", "round_id") if what == "round" else ("runs", "run_id")
    [row] = rows(table)
    assert (response.status_code, response.json()) == (202, {key: row[key]})
    assert payloads(agent) == [{"operation": OPERATIONS[what], key: row[key]}]
    assert row["status"] == ("working" if what == "round" else "running")
    assert row["heard_at"] is not None


def test_a_start_records_its_settings(client, agent):
    start(client, "evaluation")
    run = get_run(client, payloads(agent)[0]["run_id"])
    assert (run["kind"], run["eval_set"], run["tiny"]) == ("evaluation", "held_out", 1)
    assert (run["concurrency"], run["version"]) == (5, 1)
    assert (run["model"], run["reasoning_effort"]) == (
        "anthropic.claude-sonnet-4-6",
        "medium",
    )
    assert len(run["claims"]) == 5
    client.post(f"/api/runs/{run['run_id']}/finish")

    start(client, "dispatch")
    run = client.get("/api/dispatches/latest", headers=DANA).json()
    assert (run["kind"], run["concurrency"], run["claims"]) == ("dispatch", 3, [])
    assert (run["model"], run["reasoning_effort"]) == (
        "anthropic.claude-sonnet-4-6",
        "medium",
    )


def test_a_round_records_who_started_it(client, agent):
    start(client, "round")
    [found] = client.get("/api/rounds", headers=DANA).json()
    assert found["started_by_name"] == "Dana Whitfield"
    assert found["version_before"] == 1
    assert found["settings"]["round_spending_limit"] == 5.0


NAMED = {"dispatch": A_DISPATCH, "evaluation": AN_EVALUATION, "round": IMPROVING}


def at_the_same_moment(client, *whats):
    """Ask for the starts at the same moment, and return each with its response."""
    barrier = Barrier(len(whats))

    def send(what):
        barrier.wait()
        return what, start(client, what)

    with ThreadPoolExecutor(len(whats)) as pool:
        return list(pool.map(send, whats))


@pytest.mark.parametrize(("one", "other"), combinations_with_replacement(STARTS, 2))
def test_two_starts_at_the_same_moment_start_one(client, agent, one, other):
    answers = at_the_same_moment(client, one, other)
    (first, started), (_, refused) = sorted(
        answers, key=lambda answer: answer[1].status_code
    )
    assert started.status_code == 202
    assert refusal(refused) == (409, NAMED[first])
    assert len(rows("runs")) + len(rows("rounds")) == len(agent) == 1


def test_a_start_that_finds_the_lock_changed_since_its_read_is_refused(
    client, agent, monkeypatch
):
    transact = store.transact

    def another_start_first(*writes):
        monkeypatch.setattr(store, "transact", transact)
        records.dispatch("run-9")
        transact(*writes)

    monkeypatch.setattr(store, "transact", another_start_first)
    assert refusal(start(client, "evaluation")) == (409, A_DISPATCH)
    assert [run["run_id"] for run in rows("runs")] == ["run-9"]
    assert agent == []


def test_an_evaluation_of_25_claims_is_one_transaction(client, agent, monkeypatch):
    sizes, transact = [], store.transact

    def counted(*writes):
        sizes.append(len(writes))
        transact(*writes)

    monkeypatch.setattr(store, "transact", counted)
    body = {"eval_set": "held_out", "tiny": False, "concurrency": 5}
    assert client.post("/api/evaluations", json=body, headers=DANA).status_code == 202
    # Its run, its number, 25 copies and the lock.
    assert sizes == [28]
    assert len(rows("runs")[0]["claims"]) == 25


def test_two_reviews_at_the_same_moment_record_one(client, agent):
    waiting_round(client)
    path = "/api/rounds/round-1"
    reject = (f"{path}/rejection", {"reason": "Too broad."})
    assert at_once(client, (f"{path}/approval", None), reject) == [200, 409]
    assert len(get_round(client)["decisions"]) == len(agent) == 1


@pytest.mark.parametrize("decision", ["approval", "rejection"])
def test_a_review_is_recorded_and_the_agent_carries_the_round_on(
    client, agent, decision
):
    proposal = waiting_round(client)["proposal"]
    last_heard("rounds", "round-1", 60)
    assert review(client, decision).status_code == 200
    found = get_round(client)
    [recorded] = found["decisions"]
    assert (found["status"], found["proposal"]) == ("working", None)
    assert recorded["proposal_id"] == proposal["proposal_id"]
    assert recorded["args"] == RECORDED
    assert (recorded["decision"], recorded["reason"]) == (
        ("approve", None) if decision == "approval" else ("reject", "Too broad.")
    )
    assert recorded["handler_name"] == "Dana Whitfield"
    sent = {"round_id": "round-1", "proposal_id": proposal["proposal_id"]}
    assert payloads(agent) == [{"operation": "carry_round_on", **sent}]
    # The wait for a handler isn't silence.
    assert refusal(start(client, "dispatch")) == (409, IMPROVING)


def test_each_proposal_has_an_id_of_its_own(client):
    first = waiting_round(client)["proposal"]
    records.review("round-1", "reject", "No.")
    path = "/api/improver/rounds/round-1/proposal"
    second = client.post(path, json={"tool": "propose_change", "args": CHANGE}).json()
    assert first["proposal_id"] != second["proposal"]["proposal_id"]


@pytest.mark.parametrize("what", ["dispatch", "evaluation"])
@pytest.mark.parametrize(("minutes", "stopped"), [(4, False), (6, True)])
def test_a_run_quiet_for_five_minutes_is_stopped_for_the_next_start(
    client, agent, what, minutes, stopped
):
    begin, reason = GOING[what]
    run_id = begin()["run_id"]
    last_heard("runs", run_id, minutes)
    response = start(client, "dispatch")
    run = get_run(client, run_id)
    if stopped:
        assert response.status_code == 202
        assert (run["status"], run["stopped_because"]) == ("stopped", QUIET)
    else:
        assert refusal(response) == (409, reason)
        assert (run["status"], run["stopped_because"]) == ("running", None)


@pytest.mark.parametrize(("minutes", "stopped"), [(4, False), (6, True)])
def test_a_round_quiet_for_five_minutes_is_stopped_with_its_evaluation(
    client, agent, minutes, stopped
):
    waiting_round(client)
    records.review("round-1", "approve")
    client.post("/api/improver/rounds/round-1/version", json=CHANGE)
    records.evaluation("eval-1", round_id="round-1", version=2)
    last_heard("rounds", "round-1", minutes)
    response = start(client, "dispatch")
    found, run = get_round(client), get_run(client, "eval-1")
    if stopped:
        assert response.status_code == 202
        assert (found["status"], found["stopped_because"]) == ("stopped", QUIET)
        assert found["stopped_by"] is None
        assert (run["status"], run["stopped_because"]) == ("stopped", QUIET)
        assert found["verdict"] == "rolled_back"
        assert start(client, "round").status_code == 409  # The dispatch is going.
    else:
        assert refusal(response) == (409, IMPROVING)
        assert (found["status"], run["status"]) == ("working", "running")


def test_a_rounds_evaluation_is_never_stopped_on_its_own(client, agent):
    waiting_round(client)
    records.evaluation("eval-1", round_id="round-1")
    last_heard("runs", "eval-1", 60)
    assert start(client, "dispatch").status_code == 202
    assert get_run(client, "eval-1")["status"] == "running"


def test_a_round_waiting_for_a_handler_is_never_quiet(client, agent):
    waiting_round(client)
    last_heard("rounds", "round-1", 60)
    start(client, "dispatch")
    assert get_round(client)["status"] == "waiting"


@pytest.mark.parametrize("table", ["runs", "rounds"], ids=["run", "round"])
def test_a_word_from_the_agent_keeps_its_work_going(client, agent, table):
    if table == "runs":
        records.dispatch()
        key, path = "run-1", "/api/runs/run-1/word"
    else:
        records.open_round()
        key, path = "round-1", "/api/improver/rounds/round-1/word"
    last_heard(table, key, 60)
    assert client.post(path).status_code == 200
    assert start(client, "dispatch").status_code == 409


NOT_TAKEN = {
    "refused": (refuses, 409, BUSY),
    "out of reach": (out_of_reach, 503, NOT_RUNNING),
}


@pytest.mark.parametrize("what", STARTS)
@pytest.mark.parametrize("answer", NOT_TAKEN.values(), ids=NOT_TAKEN)
def test_a_start_the_agent_didnt_take_is_stopped_with_the_reason(
    client, monkeypatch, what, answer
):
    reply, status, why = answer
    stand_in(monkeypatch, reply)
    assert refusal(start(client, what)) == (status, why)
    [row] = rows("rounds" if what == "round" else "runs")
    assert (row["status"], row["stopped_because"]) == ("stopped", why)
    stand_in(monkeypatch, accepts)
    assert start(client, what).status_code == 202


@pytest.mark.parametrize(("reply", "status", "why"), NOT_TAKEN.values(), ids=NOT_TAKEN)
def test_a_review_the_agent_didnt_take_is_cleared_and_the_proposal_waits(
    client, monkeypatch, reply, status, why
):
    before = waiting_round(client)
    stand_in(monkeypatch, reply)
    assert refusal(review(client)) == (status, why)
    assert get_round(client) == before
    stand_in(monkeypatch, accepts)
    assert review(client, "rejection").status_code == 200


def test_a_review_stays_if_its_round_has_moved_on(client, monkeypatch):
    waiting_round(client)

    def stopped_meanwhile(request):
        client.post("/api/rounds/round-1/stop", headers=DANA)
        return refuses(request)

    stand_in(monkeypatch, stopped_meanwhile)
    assert review(client).status_code == 409
    found = get_round(client)
    assert (found["status"], found["proposal"]) == ("stopped", None)
    assert len(found["decisions"]) == 1


@pytest.mark.parametrize("what", STARTS)
def test_a_start_that_timed_out_is_left_going(client, monkeypatch, what):
    stand_in(monkeypatch, times_out)
    assert refusal(start(client, what)) == (504, NO_ANSWER)
    [row] = rows("rounds" if what == "round" else "runs")
    assert row["status"] in {"working", "running"}
    assert row["stopped_because"] is None


def test_a_review_that_timed_out_stands(client, monkeypatch):
    waiting_round(client)
    stand_in(monkeypatch, times_out)
    assert refusal(review(client)) == (504, NO_ANSWER)
    found = get_round(client)
    assert (found["status"], len(found["decisions"])) == ("working", 1)


@pytest.mark.parametrize("what", [*STARTS, "review"])
def test_the_write_is_committed_before_the_agent_is_asked(client, monkeypatch, what):
    seen = []

    def look(request):
        seen.append([row["status"] for row in [*rows("runs"), *rows("rounds")]])
        return accepts(request)

    if what == "review":
        waiting_round(client)
    stand_in(monkeypatch, look)
    response = review(client) if what == "review" else start(client, what)
    assert response.is_success
    assert seen == [["running" if what in {"dispatch", "evaluation"} else "working"]]


def test_a_run_is_stopped_by_its_id_alone(client):
    records.dispatch("run-1")
    records.dispatch("run-2")
    records.open_round()
    body = {"reason": "RuntimeError: The model is unavailable"}
    stopped = client.post("/api/runs/run-1/stop", json=body).json()
    assert (stopped["status"], stopped["stopped_because"]) == (
        "stopped",
        body["reason"],
    )
    assert stopped["may_start"] is False
    assert get_run(client, "run-2")["status"] == "running"
    assert get_run(client, "run-2")["may_start"] is True
    assert get_round(client)["status"] == "working"


def test_a_run_that_has_ended_keeps_how_it_ended(client):
    records.dispatch("run-1")
    client.post("/api/runs/run-1/finish")
    records.dispatch("run-2")
    for reason in ["First", "Second"]:
        client.post("/api/runs/run-2/stop", json={"reason": reason})
        client.post("/api/runs/run-1/stop", json={"reason": reason})
    finished, stopped = get_run(client), get_run(client, "run-2")
    assert (finished["status"], finished["stopped_because"]) == ("finished", None)
    assert (stopped["status"], stopped["stopped_because"]) == ("stopped", "First")


def test_a_round_that_fails_stops_its_evaluation_and_no_other_work(client):
    records.open_round()
    records.open_round("round-2")
    records.evaluation("eval-1", round_id="round-1")
    records.evaluation("eval-2", round_id="round-2")
    records.dispatch()
    body = {"reason": "RuntimeError: No"}
    failed = client.post("/api/improver/rounds/round-1/failure", json=body).json()
    assert (failed["status"], failed["stopped_because"]) == ("stopped", body["reason"])
    evaluation = get_run(client, "eval-1")
    assert (evaluation["status"], evaluation["stopped_because"]) == (
        "stopped",
        body["reason"],
    )
    assert get_round(client, "round-2")["status"] == "working"
    for run_id in ["eval-2", "run-1"]:
        assert get_run(client, run_id)["status"] == "running"

    client.post("/api/improver/rounds/round-1/failure", json={"reason": "Again"})
    assert get_round(client)["stopped_because"] == body["reason"]


def test_a_handler_who_stops_a_round_stops_its_evaluation(client):
    records.open_round()
    records.evaluation("eval-1", round_id="round-1")
    client.post("/api/rounds/round-1/stop", headers=DANA)
    run, found = get_run(client, "eval-1"), get_round(client)
    assert (found["status"], found["stopped_by"]) == ("stopped", "HND-01")
    assert run["status"] == "stopped"
    assert run["stopped_because"] == "Dana Whitfield stopped the round"
    listed = client.get("/api/evaluations", headers=DANA).json()[0]
    assert listed["stopped_because"] == run["stopped_because"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (
            "/api/runs/dispatch",
            {"run_id": "run-1", "concurrency": 3, **records.SETTINGS},
        ),
        ("/api/improver/rounds", {"round_id": "round-1", "started_by": "HND-01"}),
        (
            "/api/improver/rounds/round-1/decisions",
            {"decision": "approve", "reason": None, "handler_id": "HND-01"},
        ),
        ("/api/runs/stop", None),
    ],
)
def test_the_agents_key_cant_start_a_dispatch_or_a_round_or_record_a_review(
    client, path, body
):
    if path.endswith("decisions"):
        waiting_round(client)
    response = client.post(path, json=body)
    assert response.status_code in {404, 405}
    assert rows("runs") == []


@pytest.mark.parametrize("round_id", [None, "round-1", "round-9"])
def test_the_agent_creates_only_an_open_rounds_evaluations(client, round_id):
    records.open_round()
    client.post("/api/rounds/round-1/stop", headers=DANA)
    body = {
        "run_id": "eval-1",
        "concurrency": 5,
        "eval_set": "held_out",
        "tiny": True,
        "round_id": round_id,
        **records.SETTINGS,
    }
    response = client.post("/api/runs/evaluation", json=body)
    expected = {None: 422, "round-1": 409, "round-9": 404}
    assert response.status_code == expected[round_id]
    assert rows("runs") == []
