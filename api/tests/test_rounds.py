import json

import pytest

from api import db, improvement, judge, store
from api.models import Grade, Scores, SettingValues
from api.tests import records
from api.tests.records import open_round
from api.tests.test_agent_service import accepts, stand_in
from api.tests.test_evaluations import decide
from api.tests.tokens import DANA, MARCUS

LAB = SettingValues.model_validate(
    json.loads(db.DATA.joinpath("improvement.json").read_text())
    | {"approval_limit": 1000.0}
)
NOVA, DEEPSEEK = "global.amazon.nova-2-lite-v1:0", "deepseek.v3.2"
ERGO = "global.amazon.ergo-1.0"
SONNET = "anthropic.claude-sonnet-4-6"


def scores(accuracy, grade, cost, seconds):
    return Scores(
        runs=2,
        accuracy=accuracy,
        grade=grade,
        cost_per_claim=cost,
        seconds_per_claim=seconds,
        decision_accuracy=accuracy,
        cost_of_mistakes=0.0,
        straight_through=1.0,
    )


OLD = scores(0.64, 1.80, 0.0012, 20.0)


@pytest.mark.parametrize(
    ("new", "kept", "why"),
    [
        (scores(0.76, 1.85, 0.0020, 22.0), True, "accuracy improved"),
        (scores(0.68, 1.90, 0.0030, 20.0), False, "cost_per_claim got worse"),
        (scores(0.66, 1.85, 0.0012, 16.0), True, "seconds_per_claim improved"),
        (
            scores(0.66, 1.85, 0.0012, 19.0),
            False,
            "no score improved by more than the noise",
        ),
        (
            scores(0.55, 1.85, 0.0012, 16.0),
            False,
            "it missed the objectives on accuracy",
        ),
        (scores(0.76, None, 0.0012, 16.0), False, "it has no grade"),
    ],
)
def test_the_rule_keeps_or_rolls_back_as_worked_out_by_hand(new, kept, why):
    assert improvement.keep_or_roll_back(new, OLD, LAB) == (kept, why)


def path(round_id="round-1", rest=""):
    return f"/api/improver/rounds/{round_id}{rest}"


def run_evaluation(client, run_id, **fields):
    """An evaluation, each copy referred at a cost, then finished; with
    decide_all=False its copies are never started."""
    cost, decide_all = fields.pop("cost", 0.0), fields.pop("decide_all", True)
    given = {"tiny": False, "round_id": "round-1", **fields}
    run = records.evaluation(run_id, concurrency=25, **given)
    for claim in run["claims"] if decide_all else []:
        decide(client, claim["claim_id"], "refer", 0.0)
        call = {
            "thread_id": "thread-1",
            "run_id": run_id,
            "input_tokens": 1,
            "output_tokens": 1,
            "cost": cost,
        }
        client.post(f"/api/claims/{claim['claim_id']}/model-calls", json=call)
    return client.post(f"/api/runs/{run_id}/finish").json()


def propose_and_approve(client, args, tool="propose_change"):
    client.post(path(rest="/proposal"), json={"tool": tool, "args": args})
    records.review("round-1", "approve")


CHANGE = {
    "instructions": "Read the policy first.",
    "model": NOVA,
    "reasoning_effort": "default",
    "reason": "Fewer misses.",
}


def test_scores_count_only_finished_whole_set_round_evaluations(client):
    open_round()
    run_evaluation(client, "eval-1")
    counted = improvement_scores(client)
    run_evaluation(client, "eval-2", round_id=None)
    run_evaluation(client, "eval-3", tiny=True)
    run_evaluation(client, "eval-4", decide_all=False)  # never started: stopped
    assert client.get("/api/runs/eval-4").json()["status"] == "stopped"
    assert improvement_scores(client) == counted
    assert counted is not None
    assert counted.runs == 1


def test_a_rounds_evaluation_with_a_claim_left_in_progress_doesnt_count(client):
    open_round()
    run_evaluation(client, "eval-1")
    counted = improvement_scores(client)
    run = records.evaluation("eval-2", tiny=False, round_id="round-1")
    left, *others = [claim["claim_id"] for claim in run["claims"]]
    for claim_id in others:
        decide(client, claim_id, "refer", 0.0)
    client.post(f"/api/claims/{left}/start", json={"thread_id": "thread-1"})
    found = client.post("/api/runs/eval-2/finish").json()
    assert (found["status"], found["stopped_because"]) == (
        "stopped",
        "The agent couldn't complete 1 of its 25 claims",
    )
    assert improvement_scores(client) == counted

    # As one was recorded before, which records may still hold.
    older = store.found("runs", "Run", run_id="eval-2")
    store.put("runs", {**older, "status": "finished"})
    assert improvement_scores(client) == counted


def test_the_evaluations_list_names_each_ones_round(client):
    open_round()
    run_evaluation(client, "eval-1")
    run_evaluation(client, "eval-2", round_id=None)
    listed = client.get("/api/evaluations", headers=DANA).json()
    assert [(e["run_id"], e["round_id"]) for e in listed] == [
        ("eval-2", None),
        ("eval-1", "round-1"),
    ]


def test_the_versions_list_gives_each_versions_held_out_scores(client):
    open_round()
    run_evaluation(client, "eval-1")
    run_evaluation(client, "eval-2", eval_set="evaluation")
    versions = client.get("/api/configuration/versions", headers=DANA).json()
    counted = improvement_scores(client)
    assert counted is not None
    assert versions[0]["held_out"]["runs"] == 1
    assert versions[0]["held_out"]["accuracy"] == counted.accuracy
    assert "held_out" not in client.get("/api/configuration/versions/1").json()
    assert "held_out" not in client.get("/api/configuration/current").json()


def improvement_scores(client):
    return improvement.scores(1, "held_out")


OPUS = {"model": "anthropic.claude-opus-4-6-v1", "reasoning_effort": "low"}
NOVA_JUDGE = {"model": NOVA, "reasoning_effort": "default"}


def choose_judge(client, chosen):
    response = client.put("/api/settings/judge", json=chosen, headers=DANA)
    assert response.status_code == 200


def finish_round(client):
    assert client.post(path(rest="/finish")).status_code == 200


def test_a_round_counts_only_the_evaluations_its_own_judge_graded(client):
    """Two judges may not grade alike, so the next round starts from none."""
    open_round()
    run_evaluation(client, "eval-1")
    finish_round(client)
    choose_judge(client, NOVA_JUDGE)
    open_round("round-2")
    second = improvement.find_round("round-2")
    assert client.get(path("round-2", "/results")).json()["scores"]["held_out"] is None
    assert improvement.first_wanted(second) == 3

    run_evaluation(client, "eval-2", round_id="round-2")
    results = client.get(path("round-2", "/results")).json()
    assert results["scores"]["held_out"]["runs"] == 1
    assert (
        client.get("/api/evaluations/eval-2", headers=DANA).json()["judge"]
        == NOVA_JUDGE
    )


def test_a_judge_chosen_again_finds_the_evaluations_it_graded(client):
    open_round()
    run_evaluation(client, "eval-1")
    finish_round(client)
    choose_judge(client, NOVA_JUDGE)
    choose_judge(client, OPUS)
    open_round("round-2")
    assert improvement.first_wanted(improvement.find_round("round-2")) == 2


def test_a_round_keeps_the_judge_it_started_with(client):
    open_round()
    run_evaluation(client, "eval-1")
    choose_judge(client, NOVA_JUDGE)
    run_evaluation(client, "eval-2")
    judged = [
        client.get(f"/api/evaluations/{run}", headers=DANA).json()["judge"]["model"]
        for run in ["eval-1", "eval-2"]
    ]
    assert judged == [OPUS["model"]] * 2
    results = client.get(path(rest="/results")).json()
    assert results["scores"]["held_out"]["runs"] == 2


def test_the_versions_list_scores_each_version_by_its_latest_judge_alone(client):
    open_round()
    run_evaluation(client, "eval-1")
    finish_round(client)
    choose_judge(client, NOVA_JUDGE)
    before = improvement_scores(client)
    assert before is not None  # Still there to see.
    assert before.runs == 1
    open_round("round-2")
    run_evaluation(client, "eval-2", round_id="round-2")
    after = improvement_scores(client)
    assert after is not None
    assert after.runs == 1


def test_the_improvers_view_holds_no_held_out_claim_or_reason(client):
    open_round()
    run_evaluation(client, "eval-1", eval_set="evaluation")
    run_evaluation(client, "eval-2")
    view = client.get(path(rest="/results")).json()
    assert view["current_version"]["version"] == 1
    assert set(view["scores"]) == {"evaluation", "held_out"}
    assert view["scores"]["held_out"]["runs"] == 1
    wrong = view["evaluation_set"]["wrong"]
    assert wrong
    assert set(wrong[0]) == {
        "claim_id",
        "agent",
        "handler",
        "judge",
    }
    assert set(wrong[0]["handler"]) == {"decision", "payout", "reason", "reference"}
    assert view["budget_left"] == 5.0
    assert set(view["models_allowed"]) == {
        NOVA,
        DEEPSEEK,
        "anthropic.claude-opus-4-6-v1",
        ERGO,
        "nvidia.nemotron-super-3-120b",
        "anthropic.claude-sonnet-4-6",
    }
    text = json.dumps(view)
    for held in db.load("evals/held_out_decisions.json"):
        assert held["claim_id"] not in text
        assert held["reason"] not in text


def test_nothing_takes_effect_without_an_approval(client):
    open_round()
    client.post(path(rest="/proposal"), json={"tool": "propose_change", "args": CHANGE})
    assert client.post(path(rest="/version"), json=CHANGE).status_code == 409
    assert len(client.get("/api/configuration/versions", headers=DANA).json()) == 1
    records.review("round-1", "reject", "Too broad.")
    rejected = client.get("/api/rounds/round-1").json()
    assert rejected["decisions"][0]["reason"] == "Too broad."
    assert rejected["decisions"][0]["handler_name"] == "Dana Whitfield"
    assert client.post(path(rest="/version"), json=CHANGE).status_code == 409
    propose_and_approve(client, CHANGE)
    version = client.post(path(rest="/version"), json=CHANGE).json()
    assert (version["version"], version["status"]) == (2, "trying")
    assert client.get("/api/configuration/current").json()["version"] == 1


def test_approving_checks_the_handler_and_the_proposal(client, monkeypatch):
    open_round()
    asked = stand_in(monkeypatch, accepts)
    assert client.post("/api/rounds/round-1/approval", headers=DANA).status_code == 409
    client.post(path(rest="/proposal"), json={"tool": "propose_change", "args": CHANGE})
    assert (
        client.post("/api/rounds/round-1/approval", headers=MARCUS).status_code == 403
    )
    assert client.post("/api/rounds/round-1/approval").status_code == 401
    assert client.post("/api/rounds/round-1/stop", headers=DANA).status_code == 200
    refused = client.post("/api/rounds/round-1/approval", headers=DANA)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Round 1 is stopped",
    )
    assert asked == []


def test_the_estimate_is_checked_against_whats_left(client):
    open_round()
    # $0.0165 a claim on Sonnet, so $0.0037 on DeepSeek, whose input tokens cost
    # 0.74 / 3.3 as much, and 75 claims.
    run_evaluation(client, "eval-1", round_id=None, cost=0.0165)
    client.post(
        path(rest="/model-calls"),
        json={"input_tokens": 1, "output_tokens": 1, "cost": 4.80},
    )
    propose_and_approve(client, {**CHANGE, "model": DEEPSEEK})
    client.post(path(rest="/version"), json={**CHANGE, "model": DEEPSEEK})
    check = client.post(path(rest="/evaluations")).json()
    assert check["allowed"] is False
    assert check["estimate"] == pytest.approx(0.2775)
    assert check["left"] == pytest.approx(0.20)
    assert "$0.2775" in check["message"]
    assert "$0.2000" in check["message"]
    assert (
        client.get("/api/configuration/versions", headers=DANA).json()[0]["status"]
        == "rolled_back"
    )
    found = improvement.find_round("round-1")
    assert improvement.estimate(found, SONNET) == pytest.approx(1.2375)


def test_the_estimate_counts_the_judge(client, monkeypatch):
    """$0.0125 a claim for the claim agent and $0.0025 for its grade, for 75 claims."""
    graded = Grade(score=2, letter="B", same_grounds=1, same_section=1, cost=0.0025)
    monkeypatch.setattr(judge, "grade", lambda handler, agent, chosen: graded)
    open_round()
    run_evaluation(client, "eval-1", round_id=None, cost=0.0125)
    found = improvement.find_round("round-1")
    assert improvement.estimate(found, SONNET) == pytest.approx(1.125)


def test_a_round_that_spent_its_limit_starts_no_more_claims(client):
    open_round()
    propose_and_approve(client, CHANGE)
    client.post(path(rest="/version"), json=CHANGE)
    body = {
        "run_id": "eval-1",
        "eval_set": "held_out",
        "tiny": True,
        "concurrency": 5,
        "model": NOVA,
        "reasoning_effort": "default",
        "version": 2,
        "round_id": "round-1",
    }
    client.post("/api/runs/evaluation", json=body)
    assert client.get("/api/runs/eval-1").json()["may_start"] is True
    client.post(
        path(rest="/model-calls"),
        json={"input_tokens": 1, "output_tokens": 1, "cost": 5.0},
    )
    assert client.get("/api/runs/eval-1").json()["may_start"] is False
    assert client.post("/api/runs/eval-1/finish").json()["status"] == "stopped"
    verdict = client.post(path(rest="/verdict")).json()
    assert (verdict["verdict"], verdict["why"]) == (
        "rolled_back",
        "its evaluations were stopped",
    )
    assert verdict["cost"] == pytest.approx(5.0)


def test_a_stopped_round_refuses_everything_and_rolls_back_its_version(client):
    open_round()
    propose_and_approve(client, CHANGE)
    client.post(path(rest="/version"), json=CHANGE)
    assert client.post("/api/rounds/round-1/stop", headers=MARCUS).status_code == 403
    stopped = client.post("/api/rounds/round-1/stop", headers=DANA).json()
    assert (stopped["status"], stopped["verdict"]) == ("stopped", "rolled_back")
    assert client.get("/api/configuration/current").json()["version"] == 1
    for rest, body in [
        ("/proposal", {"tool": "propose_change", "args": CHANGE}),
        ("/version", CHANGE),
        ("/verdict", None),
        ("/recipe", {"recipe": "New.", "reason": "Better."}),
        ("/model-calls", {"input_tokens": 1, "output_tokens": 1, "cost": 0.1}),
    ]:
        assert client.post(path(rest=rest), json=body).status_code == 409, rest
    body = {
        "run_id": "eval-9",
        "eval_set": "held_out",
        "tiny": True,
        "concurrency": 5,
        "model": NOVA,
        "reasoning_effort": "default",
        "version": 1,
        "round_id": "round-1",
    }
    assert client.post("/api/runs/evaluation", json=body).status_code == 409


def test_a_round_stopped_after_its_verdict_keeps_its_version(client, monkeypatch):
    open_round()
    run_evaluation(client, "eval-1")
    propose_and_approve(client, CHANGE)
    client.post(path(rest="/version"), json=CHANGE)
    monkeypatch.setattr(
        improvement,
        "keep_or_roll_back",
        lambda new, old, settings: (True, "accuracy improved"),
    )
    assert client.post(path(rest="/verdict")).json()["verdict"] == "kept"
    client.post("/api/rounds/round-1/stop", headers=DANA)
    assert client.get("/api/configuration/current").json()["version"] == 2


def test_a_round_keeps_its_settings(client):
    open_round()
    settings = client.get("/api/settings", headers=DANA).json()
    client.put(
        "/api/settings",
        json={
            **{k: v for k, v in settings.items() if k != "changes"},
            "round_spending_limit": 2.0,
        },
        headers=DANA,
    )
    assert (
        client.get("/api/rounds/round-1").json()["settings"]["round_spending_limit"]
        == 5.0
    )


def test_a_rounds_cost_is_its_improver_its_claim_agents_and_its_judge(client):
    open_round()
    run_evaluation(client, "eval-1", tiny=True, cost=0.01)
    run_evaluation(client, "eval-2", tiny=True, cost=0.02, round_id=None)
    client.post(
        path(rest="/model-calls"),
        json={"input_tokens": 1, "output_tokens": 1, "cost": 0.03},
    )
    store.put(
        "grades",
        {
            "claim_id": "CLM-1104-E1",
            "run_id": "eval-1",
            "score": 2,
            "letter": "B",
            "same_grounds": 1,
            "same_section": 1,
            "cost": 0.004,
        },
    )
    assert client.get("/api/rounds/round-1").json()["cost"] == pytest.approx(
        0.05 + 0.03 + 0.004
    )


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("post", "/api/rounds", None),
        ("post", "/api/rounds/round-1/stop", None),
        ("post", "/api/rounds/round-1/approval", None),
        ("post", "/api/rounds/round-1/rejection", {"reason": "No."}),
    ],
)
def test_round_actions_need_a_handler_who_can_sign_off_over_the_limit(
    client, monkeypatch, method, url, body
):
    open_round()
    client.post(path(rest="/proposal"), json={"tool": "propose_change", "args": CHANGE})
    called = stand_in(monkeypatch, accepts)
    before = client.get("/api/rounds/round-1").json()
    assert getattr(client, method)(url, json=body).status_code == 401
    assert getattr(client, method)(url, json=body, headers=MARCUS).status_code == 403
    assert called == []
    assert client.get("/api/rounds/round-1").json() == before


def test_the_improver_reads_its_instructions_and_its_recipe(client):
    found = client.get("/api/instructions/improver").json()
    assert found["agent"] == "improver"
    assert "Follow your recipe one step at a time." in found["instructions"]
    assert client.get("/api/instructions/claim").status_code == 422
    recipe = client.get("/api/improver/recipes/1").json()
    assert recipe["recipe"].startswith("1. Call read_results")
    assert client.get("/api/improver/recipes/9").status_code == 404


def test_a_rounds_stage_follows_its_records_and_runs(client):
    def stage():
        return client.get("/api/rounds/round-1").json()["stage"]

    def create(run_id, eval_set, version=1):
        fields = {"version": version, "round_id": "round-1"}
        records.evaluation(run_id, eval_set, tiny=False, **fields)

    open_round()
    assert stage() == "First evaluations, 1 of 3"
    create("eval-1", "evaluation")
    assert stage() == "First evaluations, 1 of 3"
    create("eval-2", "held_out")
    assert stage() == "First evaluations, 2 of 3"
    create("eval-3", "held_out")
    assert stage() == "First evaluations, 3 of 3"
    client.post("/api/rounds/round-1/stop", headers=DANA)
    assert stage() == "Stopped"


def test_a_round_after_its_first_evaluations_shows_each_later_stage(client):
    def stage():
        return client.get("/api/rounds/round-1").json()["stage"]

    open_round("round-0")
    for run_id, eval_set in [
        ("eval-1", "evaluation"),
        ("eval-2", "held_out"),
        ("eval-3", "held_out"),
    ]:
        run_evaluation(client, run_id, eval_set=eval_set, round_id="round-0")
    client.post(path("round-0", "/finish"))
    open_round()
    assert stage() == "The improver is working"
    client.post(path(rest="/proposal"), json={"tool": "propose_change", "args": CHANGE})
    assert stage() == "A change waiting for approval"
    records.review("round-1", "approve")
    client.post(path(rest="/version"), json=CHANGE)
    assert stage() == "The improver is working"
    body = {
        "run_id": "eval-4",
        "eval_set": "evaluation",
        "tiny": False,
        "concurrency": 25,
        "model": NOVA,
        "reasoning_effort": "default",
        "version": 2,
        "round_id": "round-1",
    }
    client.post("/api/runs/evaluation", json=body)
    assert stage() == "Evaluations of version 2, 1 of 3"
    client.post(
        path(rest="/proposal"),
        json={
            "tool": "propose_recipe",
            "args": {"recipe": "New.", "reason": "Better."},
        },
    )
    assert stage() == "A recipe waiting for approval"
    client.post(path(rest="/finish"))
    assert stage() == "Finished"
