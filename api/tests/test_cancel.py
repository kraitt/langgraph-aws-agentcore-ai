"""Cancelling a dispatch: it's going until the agent has let go of its claims, and then
it's stopped, with the name of the handler who cancelled it."""

import pytest

from api.tests import records
from api.tests.test_going import (
    A_DISPATCH,
    agent,
    get_run,
    last_heard,
    refusal,
    rows,
    start,
)
from api.tests.tokens import DANA, MARCUS

__all__ = ["agent"]  # A fixture.

BY_DANA = "Dana Whitfield cancelled the dispatch"


def cancel(client, run_id="run-1", headers=DANA):
    return client.post(f"/api/dispatches/{run_id}/cancel", headers=headers)


def ended(run):
    return run["status"], run["stopped_because"], run["cancelling"]


def test_a_cancelled_dispatch_is_going_until_the_agent_finishes_it(client, agent):
    records.dispatch()
    assert get_run(client)["cancelling"] is False
    response = cancel(client)
    assert response.status_code == 200
    run = response.json()
    assert ended(run) == ("running", None, True)
    assert run["may_start"] is False
    assert run == client.get("/api/dispatches/latest", headers=DANA).json()
    assert refusal(start(client, "dispatch")) == (409, A_DISPATCH)

    run = client.post("/api/runs/run-1/finish").json()
    assert ended(run) == ("stopped", BY_DANA, False)
    assert run["finished_at"] is not None
    assert run["summary"]["approved"] == 0
    assert start(client, "dispatch").status_code == 202


def test_any_handler_can_cancel_and_the_first_to_is_named(client):
    records.dispatch()
    assert cancel(client, headers=MARCUS).status_code == 200
    assert cancel(client).status_code == 200
    run = client.post("/api/runs/run-1/finish").json()
    assert run["stopped_because"] == "Marcus Oyelaran cancelled the dispatch"


def test_a_dispatch_that_has_ended_cant_be_cancelled(client):
    records.dispatch()
    client.post("/api/runs/run-1/finish")
    assert refusal(cancel(client)) == (409, "The dispatch has already finished.")
    assert ended(get_run(client)) == ("finished", None, False)

    records.dispatch("run-2")
    client.post("/api/runs/run-2/stop", json={"reason": "No."})
    assert refusal(cancel(client, "run-2")) == (
        409,
        "The dispatch has already stopped.",
    )
    assert ended(get_run(client, "run-2")) == ("stopped", "No.", False)


def test_only_a_dispatch_can_be_cancelled(client):
    records.evaluation()
    assert cancel(client, "eval-1").status_code == 404
    assert cancel(client, "run-9").status_code == 404
    assert ended(get_run(client, "eval-1")) == ("running", None, False)


def test_a_dispatch_that_fails_once_its_cancelled_says_who_cancelled_it(client):
    records.dispatch()
    cancel(client)
    body = {"reason": "RuntimeError: No"}
    run = client.post("/api/runs/run-1/stop", json=body).json()
    assert ended(run) == ("stopped", BY_DANA, False)


def test_cancelling_a_dispatch_that_went_quiet_stops_it_at_once(client, agent):
    records.dispatch()
    last_heard("runs", "run-1", 6)
    assert ended(cancel(client).json()) == ("stopped", BY_DANA, False)
    assert rows("runs")[0]["status"] == "stopped"
    assert start(client, "dispatch").status_code == 202


@pytest.mark.parametrize(("minutes", "stopped"), [(4, False), (6, True)])
def test_a_cancelled_dispatch_that_goes_quiet_shows_as_stopped(
    client, agent, minutes, stopped
):
    records.dispatch()
    cancel(client)
    last_heard("runs", "run-1", minutes)
    run = client.get("/api/dispatches/latest", headers=DANA).json()
    if stopped:
        assert ended(run) == ("stopped", BY_DANA, False)
        assert start(client, "dispatch").status_code == 202
        row = rows("runs")[0]
        assert (row["status"], row["stopped_because"]) == ("stopped", BY_DANA)
    else:
        assert ended(run) == ("running", None, True)
        assert refusal(start(client, "dispatch")) == (409, A_DISPATCH)
