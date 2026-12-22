"""Resetting improvement alone: the rounds and what they made go, everything else stays,
for a handler who can sign off over the limit, while nothing is going."""

import pytest
from botocore.exceptions import ClientError

from api import going, store
from api.tests import records
from api.tests.prompt_library import shipped
from api.tests.test_agent_service import accepts, stand_in
from api.tests.test_agent_sign_in import VALUES
from api.tests.test_going import GOING, last_heard, waiting_round
from api.tests.test_rounds import CHANGE, path, propose_and_approve, run_evaluation
from api.tests.tokens import DANA, MARCUS

RESET = "/api/improvement/reset"
RECIPE = {"recipe": "Read the results first.", "reason": "Shorter."}
OF_A_CLAIM = ["claims", "steps", "model_calls", "work_times", "grades"]
EVERYTHING_ELSE = [
    "/api/claims",
    "/api/claims/CLM-1001",
    "/api/dispatches/latest",
    "/api/settings",
    "/api/evaluations/mine",
]


def get(client, *paths):
    return [client.get(path, headers=DANA).json() for path in paths]


def reset(client, headers=DANA):
    return client.post(RESET, headers=headers)


def a_finished_round(client):
    """A round that kept version 2 and wrote recipe 2, with an evaluation of its own."""
    records.open_round()
    run_evaluation(client, "eval-1", cost=0.001)
    propose_and_approve(client, CHANGE)
    created = client.post(path(rest="/version"), json=CHANGE)
    assert created.status_code == 200, created.text
    propose_and_approve(client, RECIPE, tool="propose_recipe")
    created = client.post(path(rest="/recipe"), json=RECIPE)
    assert created.status_code == 200, created.text
    assert client.post(path(rest="/finish")).status_code == 200


def other_work(client):
    """What a reset of improvement leaves: a dispatch, a handler's own evaluation and a
    change to the settings."""
    records.dispatch("run-1")
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "thread-1"})
    records.decide(client, "CLM-1001", "decline", 0)
    client.put("/api/runs/run-1/claims", json={"claim_ids": ["CLM-1001"]})
    client.post("/api/runs/run-1/finish")
    run_evaluation(client, "mine", tiny=True, round_id=None, cost=0.001)
    assert client.put("/api/settings", json=VALUES, headers=DANA).status_code == 200


def copies(run_id):
    """The records of an evaluation's copies of claims, by table."""
    number = store.found("runs", "Run", run_id=run_id)["number"]
    return kept_of(f"-E{number}")


def kept_of(ending):
    return {
        table: sum(item["claim_id"].endswith(ending) for item in store.scan(table))
        for table in OF_A_CLAIM
    }


def test_a_reset_puts_improvement_back_to_its_start(client, library):
    a_finished_round(client)
    assert len(library["claim"].versions) == len(library["recipe"].versions) == 2

    response = reset(client)
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 1
    rounds, versions, recipes, evaluations = get(
        client,
        "/api/rounds",
        "/api/configuration/versions",
        "/api/recipes",
        "/api/evaluations",
    )
    assert (rounds, evaluations) == ([], [])
    [version], [recipe] = versions, recipes
    assert (version["version"], version["current"]) == (1, True)
    assert version["instructions"] == shipped("claim")
    assert (recipe["version"], recipe["recipe"]) == (1, shipped("recipe"))
    assert len(library["claim"].versions) == len(library["recipe"].versions) == 1


def test_a_reset_deletes_what_the_rounds_evaluations_left(client):
    a_finished_round(client)
    number = store.found("runs", "Run", run_id="eval-1")["number"]
    assert kept_of(f"-E{number}")["model_calls"] == 25
    store.put("improver_calls", {"round_id": "round-1", "call_id": 1, "cost": 0.1})
    reset(client)
    assert set(kept_of(f"-E{number}").values()) == {0}
    assert store.scan("improver_calls") == []


def test_a_reset_leaves_everything_else_as_it_was(client):
    other_work(client)
    a_finished_round(client)
    before, mine = get(client, *EVERYTHING_ELSE), copies("mine")
    assert mine["claims"] > 0
    assert mine["model_calls"] > 0
    assert reset(client).status_code == 200
    assert get(client, *EVERYTHING_ELSE) == before
    assert copies("mine") == mine
    [listed] = get(client, "/api/evaluations")
    assert [evaluation["run_id"] for evaluation in listed] == ["mine"]


def test_a_reset_clears_a_round_that_waits_and_the_next_starts_as_round_1(
    client, monkeypatch
):
    waiting_round(client)
    assert reset(client).status_code == 200
    stand_in(monkeypatch, accepts)
    assert client.post("/api/rounds", headers=DANA).status_code == 202
    [[found]] = get(client, "/api/rounds")
    assert (found["number"], found["status"]) == (1, "working")
    assert (found["version_before"], found["recipe_version"]) == (1, 1)


def test_a_reset_clears_a_round_whose_agent_went_quiet(client):
    records.open_round()
    last_heard("rounds", "round-1", 6)
    assert reset(client).status_code == 200
    assert get(client, "/api/rounds") == [[]]


def test_a_start_that_read_the_records_before_a_reset_reads_them_again(client):
    began = going.naming(going.lock(), round_id="round-2")
    reset(client)
    with pytest.raises(ClientError) as refused:
        store.transact(began)
    assert store.raced(refused.value)


def test_a_reset_takes_more_records_than_one_transaction_holds(client):
    a_finished_round(client)
    first = store.found("configurations", "Version", version=1)
    many = [{**first, "version": number} for number in range(3, 130)]
    store.put_all("configurations", many)
    assert reset(client).status_code == 200
    [versions] = get(client, "/api/configuration/versions")
    assert [version["version"] for version in versions] == [1]


def test_a_second_reset_finishes_one_cut_short(client, monkeypatch):
    a_finished_round(client)
    number = store.found("runs", "Run", run_id="eval-1")["number"]
    whole = store.batch

    def cut_short(table, requests):
        raise RuntimeError("Lambda ran out of time")

    monkeypatch.setattr(store, "batch", cut_short)
    with pytest.raises(RuntimeError):
        reset(client)
    assert get(client, "/api/rounds", "/api/evaluations") == [[], []]
    assert kept_of(f"-E{number}")["claims"] == 25

    monkeypatch.setattr(store, "batch", whole)
    assert reset(client).status_code == 200
    assert set(kept_of(f"-E{number}").values()) == {0}


@pytest.mark.parametrize(
    ("headers", "code"), [(MARCUS, 403), ({}, 401)], ids=["Marcus", "no token"]
)
def test_only_a_handler_who_can_sign_off_over_the_limit_resets_improvement(
    client, anonymous, headers, code
):
    a_finished_round(client)
    response = reset(anonymous, headers)
    assert response.status_code == code
    if code == 403:
        assert response.json()["detail"] == (
            "You can't reset improvement. Dana Whitfield can."
        )
    assert len(store.scan("rounds")) == 1


@pytest.mark.parametrize("what", GOING)
def test_a_reset_is_refused_while_something_is_going(client, what):
    begin, reason = GOING[what]
    begin()
    response = reset(client)
    assert (response.status_code, response.json()["detail"]) == (409, reason)
    assert len(store.scan("runs")) + len(store.scan("rounds")) == 1
