import pytest
from boto3.dynamodb.conditions import Key

from api import db, judge, scoring, store
from api.models import EvalSet, Grade, Run
from api.tests import records
from api.tests.tokens import DANA

HELD_OUT_TINY = ["CLM-1104", "CLM-1106", "CLM-1110", "CLM-1112", "CLM-1114"]
EVALUATION_TINY = ["CLM-1007", "CLM-1015", "CLM-1017", "CLM-1020", "CLM-1021"]


def evaluation(_, run_id="eval-1", eval_set: EvalSet = "held_out", tiny=True, n=5):
    return records.evaluation(run_id, eval_set, tiny, n)


def answer_key(eval_set):
    """The handlers' decisions, read here only to check the scores by hand."""
    name = "decisions.json" if eval_set == "evaluation" else "held_out_decisions.json"
    return {d["claim_id"]: d for d in db.load(f"evals/{name}")}


def decide(client, claim_id, decision, payout, thread_id="thread-1"):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})
    return records.decide(
        client,
        claim_id,
        decision,
        payout,
        reason=f"The agent's reason on {claim_id}.",
    )


def queue(client):
    return [(c["claim_id"], c["status"]) for c in client.get("/api/claims").json()]


def test_a_seed_keeps_the_answer_key_out_of_the_queue(client):
    held_out, decisions = store.scan("held_out_claims"), store.scan("handler_decisions")
    assert (len(held_out), len(decisions)) == (25, 50)
    claims = queue(client)
    assert len(claims) == 26
    assert {status for _, status in claims} == {"waiting"}


def test_an_evaluation_works_copies_of_its_set(client):
    before = queue(client)
    run = evaluation(client)
    copies = [f"{claim_id}-E1" for claim_id in HELD_OUT_TINY]
    assert (run["kind"], run["status"], run["number"]) == ("evaluation", "running", 1)
    assert (run["eval_set"], run["tiny"], run["concurrency"]) == ("held_out", True, 5)
    assert (run["model"], run["reasoning_effort"]) == (
        "anthropic.claude-sonnet-4-6",
        "medium",
    )
    assert [c["claim_id"] for c in run["claims"]] == copies
    assert {c["status"] for c in run["claims"]} == {"waiting"}
    for copy, original in zip(copies, HELD_OUT_TINY, strict=True):
        claim = client.get(f"/api/claims/{copy}").json()
        assert (claim["copy_of"], claim["evaluation_id"]) == (original, "eval-1")
        assert (claim["status"], claim["failures"]) == ("waiting", 0)
        assert store.found("claims", "Claim", claim_id=copy)["data"]["claim_id"] == copy
    assert queue(client) == before


def test_a_customer_s_claims_leave_out_an_evaluation_s_copies(client):
    """The index holds none of the copies, so reading a customer's claims takes no
    longer with each evaluation, and a copy still names its customer."""

    def indexed():
        return store.query("claims", mine, index="by_customer")

    def shown():
        profile = client.get(f"/api/customers/{customer_id}/profile", headers=DANA)
        return [claim["claim_id"] for claim in profile.json()["claims"]]

    run = evaluation(client, eval_set="evaluation")
    copy_id = run["claims"][0]["claim_id"]
    copy = client.get(f"/api/claims/{copy_id}").json()
    original = client.get(f"/api/claims/{copy['copy_of']}").json()
    for name in ["customer_id", "customer_name"]:
        assert copy[name] == original[name]
    customer_id = copy["customer_id"]
    mine = Key("customer_id").eq(customer_id)
    before = shown()
    assert copy["copy_of"] in before
    assert [claim["claim_id"] for claim in indexed()] == before

    # As copies were made before, which records may still hold.
    older = store.found("claims", "Claim", claim_id=copy_id)
    store.put("claims", {**older, "customer_id": customer_id})
    assert copy_id in [claim["claim_id"] for claim in indexed()]
    assert shown() == before


def test_the_evaluation_sets_copies_are_the_queue_claims_as_seeded(client):
    decide(client, "CLM-1001", "approve", 420.0)
    run = evaluation(client, eval_set="evaluation", tiny=False, n=25)
    assert len(run["claims"]) == 25
    copy = client.get("/api/claims/CLM-1001-E1").json()
    assert (copy["status"], copy["decision"], copy["thread_id"]) == (
        "waiting",
        None,
        None,
    )
    assert copy["story"] == client.get("/api/claims/CLM-1001").json()["story"]
    tiny = evaluation(client, "eval-2", "evaluation", tiny=True)
    assert [c["claim_id"] for c in tiny["claims"]] == [
        f"{claim_id}-E2" for claim_id in EVALUATION_TINY
    ]


def test_a_copy_holds_nothing_from_the_handlers_decision(client):
    evaluation(client)
    key = answer_key("held_out")
    for original in HELD_OUT_TINY:
        copy = client.get(f"/api/claims/{original}-E1")
        text = copy.text
        assert copy.json()["calculation"] is None
        for field in ["difficulty", "tests", "handler_id", "tiny"]:
            assert f'"{field}"' not in text
        assert key[original]["reason"] not in text


def test_nobody_signs_off_a_copy(client, agent_calls):
    evaluation(client)
    copy = "CLM-1114-E1"
    claimed = client.get(f"/api/claims/{copy}").json()["amount_claimed"]
    assert claimed > 1000
    assert decide(client, copy, "approve", 1001.0).json()["status"] == (
        "awaiting_sign_off"
    )
    response = client.post(f"/api/claims/{copy}/sign-off", headers=DANA)
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Claim {copy} is a copy for an evaluation, which nobody signs off"
    )
    assert (
        client.post(f"/api/claims/{copy}/payment", json={"amount": 1001.0}).status_code
        == 403
    )
    assert agent_calls == []


def test_an_evaluation_needs_a_set_a_version_and_a_run_id_of_its_own(client):
    records.open_round()
    body = {
        "run_id": "eval-1",
        "eval_set": "held_out",
        "tiny": True,
        "concurrency": 5,
        "round_id": "round-1",
        **records.SETTINGS,
    }

    def create(**changes):
        return client.post("/api/runs/evaluation", json={**body, **changes})

    assert create(eval_set="queue").status_code == 422
    assert create(concurrency=26).status_code == 422
    assert create(version=9).status_code == 404
    assert create().json()["version"] == 1
    response = create()
    assert response.status_code == 409
    assert response.json()["detail"] == "Run eval-1 already exists"


def run_claim(claim_id, decision, payout, **fields):
    return {
        "claim_id": claim_id,
        "status": "decided",
        "decision": decision,
        "payout": payout,
        "paid_amount": None,
        "started_at": None,
        **fields,
    }


def test_scoring_five_claims_worked_out_by_hand():
    claims = [
        run_claim("A", "approve", 420.0, cost=0.01, seconds=30.0),  # right
        run_claim("B", "approve", 330.0, cost=0.02, seconds=40.0),  # $30.00 off
        run_claim("C", "decline", 0.0, cost=0.01, seconds=20.0),  # a wrongful decline
        run_claim(
            "D", "approve", 800.0, cost=0.01, seconds=50.0, status="awaiting_sign_off"
        ),
        run_claim(
            "E", None, None, cost=0.0, seconds=10.0, status="left_for_handler"
        ),  # undecided
    ]
    handlers = {
        "A": {"decision": "approve", "payout": 420.0},
        "B": {"decision": "approve", "payout": 300.0},
        "C": {"decision": "approve", "payout": 500.0},
        "D": {"decision": "decline", "payout": 0.0},
        "E": {"decision": "decline", "payout": 0.0},
    }
    run = Run.model_validate(
        {
            "number": 1,
            "run_id": "eval-1",
            "kind": "evaluation",
            "status": "finished",
            "concurrency": 5,
            "model": "anthropic.claude-opus-4-6-v1",
            "reasoning_effort": "low",
            "version": 1,
            "eval_set": "held_out",
            "tiny": True,
            "started_at": "2026-12-06T12:00:00+00:00",
            "finished_at": "2026-12-06T12:01:15+00:00",
            "claims": claims,
            "cost": 0.05,
            "seconds": 150.0,
            "summary": None,
        }
    )
    scored = [
        scoring.score_claim(claim, claim.claim_id, None, handlers[claim.claim_id])
        for claim in run.claims
    ]
    assert [c.right for c in scored] == [True, False, False, False, False]
    assert [c.mistake_cost for c in scored] == [0.0, 30.0, 1500.0, 800.0, 50.0]
    measures = scoring.measures(run, scored)
    assert measures.decision_accuracy == pytest.approx(0.4)
    assert measures.accuracy == pytest.approx(0.2)
    assert measures.cost_of_mistakes == 2380.0
    assert measures.straight_through == pytest.approx(0.8)
    assert measures.cost_per_claim == pytest.approx(0.01)
    assert measures.seconds_per_claim == pytest.approx(30.0)
    assert measures.run_seconds == 75.0


def by_hand(key, decided):
    """The lab's measures, worked out here from the decisions themselves."""
    mistakes, matches, right, referred = 0.0, 0, 0, 0
    for original, (decision, payout) in decided.items():
        expected = key[original]
        if decision == expected["decision"]:
            matches += 1
            gap = abs(payout - expected["payout"])
            right += gap <= 1
            mistakes += gap if decision == "approve" else 0
        else:
            mistakes += {"decline": 1500, "approve": payout, "refer": 50}[decision]
        referred += decision == "refer"
    n = len(decided)
    return {
        "decision_accuracy": matches / n,
        "accuracy": right / n,
        "cost_of_mistakes": round(mistakes, 2),
        "straight_through": (n - referred) / n,
    }


def play_out(client, key):
    """Decide the tiny five's copies as the handlers did, but one wrongly and one
    left undecided, with a model call and a work time on each."""
    decided = {}
    for i, original in enumerate(HELD_OUT_TINY):
        copy, expected = f"{original}-E1", key[original]
        decision, payout = expected["decision"], expected["payout"]
        if i == 0:
            decision, payout = "refer", 0.0
        if i < 4:
            decide(client, copy, decision, payout)
            if decision == "approve" and payout <= 1000:
                client.post(f"/api/claims/{copy}/payment", json={"amount": payout})
        body = {"thread_id": "thread-1", "run_id": "eval-1"}
        call = {**body, "input_tokens": 1000, "output_tokens": 80, "cost": 0.01}
        client.post(f"/api/claims/{copy}/model-calls", json=call)
        time = {**body, "started_at": "2026-12-06T12:00:00+00:00", "seconds": 20.0}
        client.post(f"/api/claims/{copy}/work-times", json=time)
        decided[original] = (decision, payout) if i < 4 else ("refer", 0.0)
    return decided


def test_an_evaluation_decided_through_the_api_scores_as_worked_out_by_hand(client):
    key = answer_key("held_out")
    evaluation(client)
    decided = play_out(client, key)
    del decided[HELD_OUT_TINY[-1]]  # The one left undecided isn't scored.
    client.post("/api/runs/eval-1/finish")

    scored = client.get("/api/evaluations/eval-1", headers=DANA).json()
    assert scored["status"] == "finished"
    assert {k: scored["measures"][k] for k in by_hand(key, decided)} == pytest.approx(
        by_hand(key, decided)
    )
    assert scored["measures"]["cost_per_claim"] == pytest.approx(0.01)
    assert scored["measures"]["seconds_per_claim"] == pytest.approx(20.0)
    assert scored["measures"]["run_seconds"] is not None
    first = scored["claims"][0]
    assert first["claim_id"] == "CLM-1104-E1"
    assert first["copy_of"] == "CLM-1104"
    assert (first["decision"], first["right"]) == ("refer", False)
    assert first["handler_decision"] == key["CLM-1104"]["decision"]
    assert first["handler_payout"] == key["CLM-1104"]["payout"]
    assert first["reason"] == "The agent's reason on CLM-1104-E1."
    assert (first["cost"], first["seconds"]) == (pytest.approx(0.01), 20.0)
    last = scored["claims"][-1]
    assert (last["status"], last["decision"], last["payout"]) == (
        "waiting",
        None,
        None,
    )


def test_a_claim_a_finished_evaluation_left_in_progress_isnt_scored(client):
    key = answer_key("held_out")
    evaluation(client)
    decided = play_out(client, key)
    left = HELD_OUT_TINY[-1]
    del decided[left]
    start = {"thread_id": "thread-1"}
    client.post(f"/api/claims/{left}-E1/start", json=start)

    def found():
        return client.get("/api/evaluations/eval-1", headers=DANA).json()

    assert found()["not_completed"] == 0  # It's still to be worked.
    client.post("/api/runs/eval-1/finish")
    scored = found()
    assert (scored["status"], scored["claim_count"]) == ("finished", 5)
    assert scored["not_completed"] == 1
    assert {k: scored["measures"][k] for k in by_hand(key, decided)} == pytest.approx(
        by_hand(key, decided)
    )
    claim = scored["claims"][-1]
    assert (claim["claim_id"], claim["status"]) == (f"{left}-E1", "in_progress")
    assert (claim["mistake_cost"], claim["grade"]) == (0.0, None)


def test_an_f_recorded_before_for_a_claim_not_completed_isnt_counted(client):
    """Evaluations used to grade one an F at the finish, which records still hold."""
    evaluation(client)
    decide(client, f"{HELD_OUT_TINY[0]}-E1", "refer", 0.0)
    client.post("/api/runs/eval-1/finish")
    an_a = judge.UNDECIDED.model_copy(update={"score": 3.0, "letter": "A"})
    given: list[tuple[str, Grade | None]] = [
        (f"{original}-E1", judge.UNDECIDED if i else an_a)
        for i, original in enumerate(HELD_OUT_TINY)
    ]
    store.transact(*scoring.grades("eval-1", given))
    scored = client.get("/api/evaluations/eval-1", headers=DANA).json()
    assert scored["measures"]["grade"] == 3.0
    assert [bool(claim["grade"]) for claim in scored["claims"]] == [True] + [False] * 4


def test_a_claim_left_for_a_handler_is_scored_as_a_referral(client):
    key = answer_key("held_out")
    evaluation(client)
    decided = play_out(client, key)
    records.change_claim(
        f"{HELD_OUT_TINY[-1]}-E1", status="left_for_handler", failures=2
    )
    client.post("/api/runs/eval-1/finish")
    scored = client.get("/api/evaluations/eval-1", headers=DANA).json()
    assert scored["not_completed"] == 0
    assert {k: scored["measures"][k] for k in by_hand(key, decided)} == pytest.approx(
        by_hand(key, decided)
    )


def test_evaluations_list_newest_first_and_a_stopped_one_is_scored(client):
    key = answer_key("held_out")
    evaluation(client)
    decided = play_out(client, key)
    client.post("/api/runs/eval-1/stop", json={"reason": "No."})
    evaluation(client, "eval-2", "evaluation", tiny=True, n=3)

    listed = client.get("/api/evaluations", headers=DANA).json()
    assert [(e["run_id"], e["status"]) for e in listed] == [
        ("eval-2", "running"),
        ("eval-1", "stopped"),
    ]
    assert "claims" not in listed[0]
    assert (listed[0]["eval_set"], listed[0]["tiny"], listed[0]["claim_count"]) == (
        "evaluation",
        True,
        5,
    )
    stopped = listed[1]["measures"]
    assert {k: stopped[k] for k in by_hand(key, decided)} == pytest.approx(
        by_hand(key, decided)
    )
    assert stopped["run_seconds"] is None
    assert listed[0]["measures"]["straight_through"] == 0.0


def test_a_claim_still_to_be_decided_costs_nothing_until_the_run_ends(client):
    evaluation(client)

    def costs():
        scored = client.get("/api/evaluations/eval-1", headers=DANA).json()
        total = scored["measures"]["cost_of_mistakes"]
        return total, [claim["mistake_cost"] for claim in scored["claims"]]

    assert costs() == (0.0, [0.0, 0.0, 0.0, 0.0, 0.0])
    key = answer_key("held_out")
    assert key[HELD_OUT_TINY[-1]]["decision"] != "refer"
    play_out(client, key)
    assert costs() == (50.0, [50.0, 0.0, 0.0, 0.0, 0.0])
    client.post("/api/runs/eval-1/stop", json={"reason": "No."})
    assert costs() == (100.0, [50.0, 0.0, 0.0, 0.0, 50.0])


def test_the_shares_are_of_the_claims_worked_so_far_until_the_run_ends(client):
    evaluation(client)

    def shares():
        scored = client.get("/api/evaluations/eval-1", headers=DANA).json()
        listed = client.get("/api/evaluations", headers=DANA).json()[0]
        assert listed["measures"] == scored["measures"]
        measures = scored["measures"]
        names = ["decision_accuracy", "accuracy", "straight_through"]
        return [measures[name] for name in names]

    assert shares() == [0.0, 0.0, 0.0]
    decided = play_out(client, answer_key("held_out"))
    straight = sum(decision != "refer" for decision, _ in decided.values())
    assert straight > 0
    assert shares() == pytest.approx([3 / 4, 3 / 4, straight / 4])
    client.post("/api/runs/eval-1/stop", json={"reason": "No."})
    assert shares() == pytest.approx([3 / 5, 3 / 5, straight / 5])


def test_an_unknown_evaluation_is_not_found(client):
    records.dispatch()
    assert client.get("/api/evaluations/run-1", headers=DANA).status_code == 404
    assert client.get("/api/evaluations/nope", headers=DANA).status_code == 404
    assert client.get("/api/evaluations", headers=DANA).json() == []
