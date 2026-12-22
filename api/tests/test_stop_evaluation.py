"""Stopping an evaluation: it's stopped at once, with the name of the handler who
stopped it, and takes the round it's part of with it."""

import pytest

from api.tests import records
from api.tests.test_going import (
    agent,
    get_round,
    get_run,
    last_heard,
    refusal,
    start,
)
from api.tests.tokens import DANA, MARCUS

__all__ = ["agent"]  # A fixture.


def stop(client, run_id="eval-1", headers=DANA):
    return client.post(f"/api/evaluations/{run_id}/stop", headers=headers)


def test_an_evaluation_stops_at_once_and_says_who_stopped_it(client):
    records.evaluation()
    response = stop(client)
    assert response.status_code == 200
    stopped = response.json()
    assert (stopped["status"], stopped["stopped_because"]) == (
        "stopped",
        "Dana Whitfield stopped the evaluation",
    )
    assert [stopped] == client.get("/api/evaluations", headers=DANA).json()
    assert get_run(client, "eval-1")["may_start"] is False


@pytest.mark.parametrize("what", ["dispatch", "evaluation"])
def test_another_start_goes_ahead_straight_after(client, agent, what):
    records.evaluation()
    stop(client)
    assert start(client, what).status_code == 202


def test_the_agent_cant_finish_a_stopped_evaluation(client):
    records.evaluation()
    stop(client)
    assert client.post("/api/runs/eval-1/finish").status_code == 409
    client.post("/api/runs/eval-1/stop", json={"reason": "HTTPError: 409"})
    run = get_run(client, "eval-1")
    assert (run["status"], run["stopped_because"]) == (
        "stopped",
        "Dana Whitfield stopped the evaluation",
    )


def test_any_handler_can_stop_a_handlers_evaluation(client):
    records.evaluation()
    stopped = stop(client, headers=MARCUS).json()
    assert stopped["stopped_because"] == "Marcus Oyelaran stopped the evaluation"


def test_one_that_went_quiet_can_be_stopped(client):
    records.evaluation()
    last_heard("runs", "eval-1", 6)
    assert stop(client).json()["status"] == "stopped"


def test_an_evaluation_that_has_ended_cant_be_stopped(client):
    records.evaluation()
    client.post("/api/runs/eval-1/finish")
    assert refusal(stop(client)) == (409, "The evaluation has already finished.")
    assert get_run(client, "eval-1")["status"] == "finished"


def test_only_an_evaluation_can_be_stopped(client):
    records.dispatch()
    assert stop(client, "run-1").status_code == 404
    assert stop(client, "eval-9").status_code == 404
    assert get_run(client)["status"] == "running"


def test_stopping_a_rounds_evaluation_stops_the_round(client):
    records.open_round()
    records.evaluation(round_id="round-1")
    reason = "Dana Whitfield stopped the evaluation"
    stopped = stop(client).json()
    assert (stopped["status"], stopped["stopped_because"]) == ("stopped", reason)
    found = get_round(client)
    assert (found["status"], found["stopped_because"], found["stopped_by"]) == (
        "stopped",
        reason,
        "HND-01",
    )


def test_a_rounds_evaluation_is_only_for_those_who_can_stop_the_round(client):
    records.open_round()
    records.evaluation(round_id="round-1")
    assert stop(client, headers=MARCUS).status_code == 403
    assert get_run(client, "eval-1")["status"] == "running"
    assert get_round(client)["status"] == "working"
