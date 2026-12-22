"""Resetting the claims: the queue starts over and the evaluations stay, for a handler
who can sign off over the limit, while nothing is going."""

import pytest

from api import store
from api.tests import records
from api.tests.test_evaluations import HELD_OUT_TINY, decide
from api.tests.test_going import GOING, QUIET, last_heard, waiting_round
from api.tests.test_reset_improvement import (
    a_finished_round,
    copies,
    get,
    other_work,
)
from api.tests.tokens import DANA, MARCUS

THREAD = {"thread_id": "thread-1"}
GRADE = {
    "score": 2.0,
    "letter": "B",
    "same_grounds": 1.0,
    "same_section": 1.0,
    "cost": 0.001,
}
# What the evaluations are, and what they rest on.
EVALUATED = [
    "/api/evaluations",
    "/api/evaluations/mine",
    "/api/evaluations/eval-1",
    "/api/rounds",
    "/api/configuration/versions",
    "/api/recipes",
]


def status(client, claim_id="CLM-1001"):
    return client.get(f"/api/claims/{claim_id}").json()["status"]


def test_a_reset_starts_the_queue_over(client):
    before = client.get("/api/claims").json()
    client.post("/api/claims/CLM-1001/start", json=THREAD)
    records.decide(client, "CLM-1001", "decline", 0)
    records.dispatch()
    last_heard("runs", "run-1", 5)
    response = client.post("/api/reset", headers=DANA)
    assert response.status_code == 200
    assert response.json() == {"claims": len(before)}
    assert client.get("/api/claims").json() == before
    assert store.scan("runs") == []


def test_a_reset_leaves_the_evaluations_and_all_they_rest_on(client):
    """A handler's own evaluation, and a round's, with the versions they ran on."""
    other_work(client)
    a_finished_round(client)
    mine = store.found("runs", "Run", run_id="mine")
    grade = {"claim_id": mine["claims"][0], "run_id": "mine", **GRADE}
    store.put("grades", grade)
    before = get(client, *EVALUATED)
    kept = copies("mine"), copies("eval-1")
    for table in ["claims", "model_calls", "grades"]:
        assert kept[0][table] > 0
    assert len(before[4]) == len(before[5]) == 2

    assert client.post("/api/reset", headers=DANA).status_code == 200

    assert get(client, *EVALUATED) == before
    assert (copies("mine"), copies("eval-1")) == kept


def test_a_reset_clears_the_work_on_the_queue_and_the_settings(client):
    seeded = client.get("/api/settings", headers=DANA).json()["approval_limit"]
    other_work(client)
    call = {**THREAD, "run_id": "run-1", "input_tokens": 1, "output_tokens": 1}
    step = {**THREAD, "kind": "tool_call", "name": "get_claim", "content": "{}"}
    client.post("/api/claims/CLM-1002/start", json=THREAD)
    for path, body in {"model-calls": {**call, "cost": 0.1}, "steps": step}.items():
        sent = client.post(f"/api/claims/CLM-1002/{path}", json=body)
        assert sent.status_code == 200, sent.text

    client.post("/api/reset", headers=DANA)

    assert (status(client), status(client, "CLM-1002")) == ("waiting", "waiting")
    for table in ["steps", "model_calls", "work_times"]:
        assert not [i for i in store.scan(table) if "-E" not in i["claim_id"]]
    assert [run["run_id"] for run in store.scan("runs")] == ["mine"]
    [latest, settings] = get(client, "/api/dispatches/latest", "/api/settings")
    assert latest is None
    assert settings["approval_limit"] == seeded


def test_an_evaluation_after_a_reset_never_takes_an_earlier_ones_claims(client):
    """A copy's id has its evaluation's number in it, so the numbers carry on."""
    records.evaluation("eval-1")
    decide(client, f"{HELD_OUT_TINY[0]}-E1", "refer", 0.0)
    client.post("/api/runs/eval-1/finish")
    [before] = get(client, "/api/evaluations/eval-1")
    client.post("/api/reset", headers=DANA)
    again = records.evaluation("eval-2")
    assert again["number"] == 2
    assert again["claims"][0]["claim_id"] == f"{HELD_OUT_TINY[0]}-E2"
    assert get(client, "/api/evaluations/eval-1") == [before]


def test_a_reset_stops_an_evaluation_whose_agent_went_quiet_and_keeps_it(client):
    records.evaluation("eval-1")
    last_heard("runs", "eval-1", 5)
    assert client.post("/api/reset", headers=DANA).status_code == 200
    [found] = get(client, "/api/evaluations/eval-1")
    assert (found["status"], found["stopped_because"]) == ("stopped", QUIET)


def test_a_reset_leaves_a_round_waiting_for_its_review(client):
    waiting_round(client)
    before = get(client, "/api/rounds/round-1")
    assert client.post("/api/reset", headers=DANA).status_code == 200
    assert get(client, "/api/rounds/round-1") == before
    assert before[0]["status"] == "waiting"


def test_a_reset_lists_and_creates_no_tables(client, monkeypatch):
    """The app's role on Lambda may do neither, and the tables are there already."""

    def never():
        raise AssertionError("A reset never lists or creates tables")

    monkeypatch.setattr(store, "create_missing", never)
    assert client.post("/api/reset", headers=DANA).status_code == 200


@pytest.mark.parametrize(
    ("headers", "code"), [(MARCUS, 403), ({}, 401)], ids=["Marcus", "no token"]
)
def test_only_a_handler_who_can_sign_off_over_the_limit_resets_the_claims(
    client, anonymous, headers, code
):
    client.post("/api/claims/CLM-1001/start", json=THREAD)
    response = anonymous.post("/api/reset", headers=headers)
    assert response.status_code == code
    if code == 403:
        assert response.json()["detail"] == (
            "You can't reset the claims. Dana Whitfield can."
        )
    assert status(client) == "in_progress"


@pytest.mark.parametrize("going", GOING)
def test_a_reset_is_refused_while_something_is_going(client, going):
    begin, reason = GOING[going]
    begin()
    client.post("/api/claims/CLM-1001/start", json=THREAD)
    response = client.post("/api/reset", headers=DANA)
    assert (response.status_code, response.json()["detail"]) == (409, reason)
    assert status(client) == "in_progress"
    assert len(store.scan("runs")) + len(store.scan("rounds")) == 1
