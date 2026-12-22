"""Resetting the evaluations: every one goes with its copies of claims, and everything
else stays, for a handler who can sign off over the limit, while nothing is going."""

import pytest

from api import starting_over, store
from api.tests import records
from api.tests.test_going import GOING, last_heard, waiting_round
from api.tests.test_reset_improvement import (
    a_finished_round,
    copies,
    get,
    kept_of,
    other_work,
)
from api.tests.tokens import DANA, MARCUS

RESET = "/api/evaluations/reset"
EVERYTHING_ELSE = [
    "/api/claims",
    "/api/claims/CLM-1001",
    "/api/dispatches/latest",
    "/api/settings",
    "/api/recipes",
    "/api/configuration/current",
]


def reset(client, headers=DANA):
    return client.post(RESET, headers=headers)


def test_a_reset_deletes_every_evaluation_and_nothing_else(client):
    """A handler's own and a round's, with all that's kept of their claims."""
    other_work(client)
    a_finished_round(client)
    mine = store.found("runs", "Run", run_id="mine")
    grade = {"score": 2.0, "letter": "B", "same_grounds": 1.0, "same_section": 1.0}
    kept = {"claim_id": mine["claims"][0], "run_id": "mine", "cost": 0.001}
    store.put("grades", grade | kept)
    assert copies("mine")["grades"] > 0
    numbers = [run["number"] for run in store.scan("runs") if run["claims"]]
    before = get(client, *EVERYTHING_ELSE)
    [rounds] = get(client, "/api/rounds")

    response = reset(client)
    assert (response.status_code, response.json()) == (200, {"deleted": 2})

    assert get(client, "/api/evaluations") == [[]]
    assert client.get("/api/evaluations/mine", headers=DANA).status_code == 404
    queue = {claim["claim_id"] for claim in before[0]}
    assert {claim["claim_id"] for claim in store.scan("claims")} == queue
    for number in numbers:
        assert set(kept_of(f"-E{number}").values()) == {0}
    assert store.scan("grades") == []
    assert get(client, *EVERYTHING_ELSE) == before
    [left] = get(client, "/api/rounds")
    assert [(r["number"], r["verdict"]) for r in left] == [
        (r["number"], r["verdict"]) for r in rounds
    ]


def test_the_versions_stay_without_their_scores(client):
    a_finished_round(client)
    reset(client)
    [versions] = get(client, "/api/configuration/versions")
    assert [version["version"] for version in versions] == [2, 1]
    assert {str(version["held_out"]) for version in versions} == {"None"}


def test_the_next_evaluation_after_a_reset_is_evaluation_1(client):
    """Its claims are new, with nothing kept of the earlier evaluation 1's."""
    first = records.evaluation("eval-1")
    records.decide(client, first["claims"][0]["claim_id"], "refer", 0.0)
    client.post("/api/runs/eval-1/finish")
    reset(client)
    again = records.evaluation("eval-2")
    assert (first["number"], again["number"]) == (1, 1)
    assert {claim["status"] for claim in again["claims"]} == {"waiting"}
    assert [c["claim_id"] for c in again["claims"]] == [
        c["claim_id"] for c in first["claims"]
    ]
    client.post("/api/runs/eval-2/finish")
    assert records.evaluation("eval-3")["number"] == 2


def test_dispatches_keep_their_own_numbers_through_a_reset(client):
    dispatches = [records.dispatch("run-1")["number"]]
    client.post("/api/runs/run-1/finish")
    records.evaluation("eval-1")
    client.post("/api/runs/eval-1/finish")
    reset(client)
    dispatches.append(records.dispatch("run-2")["number"])
    client.post("/api/runs/run-2/finish")
    assert dispatches == [1, 2]
    assert client.get("/api/dispatches/latest", headers=DANA).json()["number"] == 2
    assert records.evaluation("eval-2")["number"] == 1


def test_evaluations_numbered_with_the_dispatches_before_carry_on(client):
    """As in an install from before the evaluations had a counter of their own."""
    store.put("counters", {"name": "runs", "number": 7})
    assert records.evaluation("eval-1")["number"] == 8
    client.post("/api/runs/eval-1/finish")
    assert records.evaluation("eval-2")["number"] == 9
    client.post("/api/runs/eval-2/finish")
    reset(client)
    assert records.evaluation("eval-3")["number"] == 1


def test_an_evaluation_started_during_a_reset_keeps_its_number(client, monkeypatch):
    records.evaluation("eval-1")
    client.post("/api/runs/eval-1/finish")
    clear = starting_over.clear_copies

    def meanwhile():
        clear()
        records.evaluation("eval-2")

    monkeypatch.setattr(starting_over, "clear_copies", meanwhile)
    assert reset(client).json() == {"deleted": 1}
    client.post("/api/runs/eval-2/finish")
    assert records.evaluation("eval-3")["number"] == 3


def test_a_reset_deletes_an_evaluation_whose_agent_went_quiet(client):
    records.evaluation("eval-1")
    last_heard("runs", "eval-1", 5)
    assert reset(client).json() == {"deleted": 1}
    assert store.scan("runs") == []


def test_a_reset_with_no_evaluations_deletes_none(client):
    assert reset(client).json() == {"deleted": 0}


def test_a_reset_is_refused_while_a_round_waits_for_its_review(client):
    """Its version would have nothing to be compared with."""
    waiting_round(client)
    response = reset(client)
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Round 1 is still open. Review its proposal or stop it first.",
    )


@pytest.mark.parametrize("what", GOING)
def test_a_reset_is_refused_while_something_is_going(client, what):
    begin, reason = GOING[what]
    begin()
    response = reset(client)
    assert (response.status_code, response.json()["detail"]) == (409, reason)
    assert len(store.scan("runs")) + len(store.scan("rounds")) == 1


@pytest.mark.parametrize(
    ("headers", "code"), [(MARCUS, 403), ({}, 401)], ids=["Marcus", "no token"]
)
def test_only_a_handler_who_can_sign_off_over_the_limit_resets_the_evaluations(
    client, anonymous, headers, code
):
    records.evaluation("eval-1")
    client.post("/api/runs/eval-1/finish")
    response = reset(anonymous, headers)
    assert response.status_code == code
    if code == 403:
        assert response.json()["detail"] == (
            "You can't reset the evaluations. Dana Whitfield can."
        )
    assert len(store.scan("runs")) == 1
