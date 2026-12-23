import threading
import time
from collections import Counter

import httpx
import pytest
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError

from agents.claims_agent import api, claim_agent, dispatcher, harness
from agents.claims_agent.tests.asking import ACCEPTED, ask, until_done
from agents.claims_agent.tests.stubs import approve, call, during, endless, stub
from agents.claims_agent.tests.stubs import decide as decided
from agents.claims_agent.tests.test_claim_agent import saved
from agents.claims_agent.tests.working import dispatch, evaluate
from api import prompts, store
from api.tests import records
from api.tests.tokens import DANA

APPROVE_1001 = approve(
    "CLM-1001",
    420.0,
    "The flight was canceled and the costs are covered.",
    "Section 3, Trip Delay",
)
DECLINE_1002 = decided(
    "decline", 0.0, "The bag was left unattended.", "Section 5, Baggage"
)
CLAIMS = [f"CLM-{n}" for n in range(1001, 1026)]


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    """The workers retry at once, so the tests don't sleep. Gives the seconds an
    evaluation would have waited between its turns at the claims left in progress."""
    quick = dispatcher.RETRY._replace(initial_interval=0.0, jitter=False)
    monkeypatch.setattr(dispatcher, "dispatcher", dispatcher.build(quick))
    waited = []
    monkeypatch.setattr(dispatcher, "sleep", waited.append)
    return waited


def only_waiting(*claim_ids):
    """Leave every other claim with a handler, so a dispatch works only these."""
    for claim in store.scan("claims"):
        if claim["claim_id"] not in claim_ids:
            records.change_claim(
                claim["claim_id"], status="left_for_handler", failures=2
            )


def start(client, claim_id, thread_id="thread-1"):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})


def decide(client, claim_id, payout):
    start(client, claim_id)
    records.decide(client, claim_id, "approve", payout)


def stand_in(client, worked):
    """Take the claim on and note it, in place of the claim agent."""

    def work_claim(claim_id, run_id):
        start(client, claim_id)
        worked.append(claim_id)
        return f"{claim_id}  worked in {run_id}"

    return work_claim


def with_models(monkeypatch, models):
    """Real claim agents, each claim on its own stub model."""
    work_claim = claim_agent.work_claim
    monkeypatch.setattr(
        claim_agent,
        "work_claim",
        lambda claim_id, run_id: work_claim(claim_id, run_id, models[claim_id]),
    )


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def tool_calls(client, claim_id):
    steps = client.get(f"/api/claims/{claim_id}/steps", headers=DANA).json()
    return [s["name"] for s in steps if s["kind"] == "tool_call"]


def test_never_more_than_n_claims_at_once(client, monkeypatch):
    only_waiting(*CLAIMS[:10])
    worked, now, most = [], [0], [0]
    lock = threading.Lock()
    take_on = stand_in(client, worked)

    def work_claim(claim_id, run_id):
        line = take_on(claim_id, run_id)
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.05)
        with lock:
            now[0] -= 1
        return line

    monkeypatch.setattr(claim_agent, "work_claim", work_claim)
    lines = dispatch("run-1", 3)

    assert sorted(worked) == CLAIMS[:10]
    assert most[0] == 3
    assert len(lines) == 10
    run = client.get("/api/runs/run-1").json()
    assert (run["status"], run["concurrency"]) == ("finished", 3)
    assert (run["model"], run["reasoning_effort"]) == (
        "anthropic.claude-sonnet-4-6",
        "medium",
    )


def test_25_claims_at_once(client, monkeypatch):
    only_waiting(*CLAIMS)
    all_at_once = threading.Barrier(25, timeout=10)
    take_on = stand_in(client, [])

    def work_claim(claim_id, run_id):
        line = take_on(claim_id, run_id)
        all_at_once.wait()
        return line

    monkeypatch.setattr(claim_agent, "work_claim", work_claim)
    assert len(dispatch("run-1", 25)) == 25


def test_work_left_partway_goes_first_then_the_oldest_waiting(client, monkeypatch):
    decide(client, "CLM-1001", 420.0)
    client.post("/api/claims/CLM-1001/payment", json={"amount": 420.0})
    decide(client, "CLM-1003", 3750.0)
    for attempt in ["run-1", "run-2"]:
        start(client, "CLM-1004", attempt)
        client.post(
            "/api/claims/CLM-1004/failure", json={"thread_id": attempt, "error": "No."}
        )
    start(client, "CLM-1005")
    start(client, "CLM-1007")
    client.post("/api/claims/CLM-1007/word")  # A resume holds it.
    decide(client, "CLM-1010", 100.0)
    worked = []
    monkeypatch.setattr(claim_agent, "work_claim", stand_in(client, worked))

    dispatch("run-1", 1)

    expected = [
        *["CLM-1010", "CLM-1005"],
        *["CLM-1008", "CLM-1011", "CLM-1018", "CLM-1015", "CLM-1012", "CLM-1023"],
        *["CLM-1021", "CLM-1002", "CLM-1017", "CLM-1013", "CLM-1014", "CLM-1009"],
        *["CLM-1016", "CLM-1022", "CLM-1025", "CLM-1019", "CLM-1024", "CLM-1006"],
        *["CLM-1020", "CLM-1901"],
    ]
    run = client.get("/api/runs/run-1").json()
    assert [claim["claim_id"] for claim in run["claims"]] == expected
    assert worked == expected


def test_a_rate_limit_carries_on_as_the_same_attempt(client, monkeypatch):
    only_waiting("CLM-1001")
    model = stub(
        call("get_claim"),
        call("get_policy"),
        ModelRateLimitError("Rate limit exceeded"),
        APPROVE_1001,
    )
    with_models(monkeypatch, {"CLM-1001": model})

    lines = dispatch("run-1", 3)

    assert lines == ["CLM-1001  decided  approve  $420.00  Section 3, Trip Delay"]
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["paid_amount"], claim["failures"]) == (
        "decided",
        420.0,
        0,
    )
    assert tool_calls(client, "CLM-1001").count("get_claim") == 1
    assert tool_calls(client, "CLM-1001").count("record_decision") == 1
    steps = client.get("/api/claims/CLM-1001/steps", headers=DANA).json()
    assert {step["thread_id"] for step in steps} == {claim["thread_id"]}


def test_a_claim_still_timing_out_stays_in_progress(client, monkeypatch):
    only_waiting("CLM-1001", "CLM-1002")
    timing_out = endless(ModelTimeoutError("Request timed out"))
    models = {"CLM-1001": stub(APPROVE_1001), "CLM-1002": timing_out}
    with_models(monkeypatch, models)

    lines = dispatch("run-1", 3)

    assert "CLM-1002  still in progress: ModelTimeoutError: Request timed out" in lines
    assert len(timing_out.received) == 3
    stuck = get(client, "CLM-1002")
    assert (stuck["status"], stuck["failures"]) == ("in_progress", 0)
    assert get(client, "CLM-1001")["status"] == "decided"
    run = client.get("/api/runs/run-1").json()
    assert run["status"] == "finished"
    assert run["summary"]["in_progress"] == ["CLM-1002"]
    assert run["summary"]["approved"] == 1

    models["CLM-1002"] = stub(DECLINE_1002)
    dispatch("run-2", 3)
    claim = get(client, "CLM-1002")
    assert (claim["status"], claim["failures"]) == ("decided", 0)
    assert claim["thread_id"] == stuck["thread_id"]


def test_a_claim_that_fails_is_tried_once_more_in_the_same_dispatch(
    client, monkeypatch
):
    only_waiting("CLM-1001", "CLM-1002")
    with_models(
        monkeypatch,
        {
            "CLM-1001": stub(RuntimeError("The model is unavailable"), APPROVE_1001),
            "CLM-1002": stub(RuntimeError("Down"), RuntimeError("Still down")),
        },
    )

    lines = dispatch("run-1", 3)

    assert len(lines) == 4
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failures"]) == ("decided", 1)
    steps = client.get("/api/claims/CLM-1001/steps", headers=DANA).json()
    assert len({step["thread_id"] for step in steps}) == 2
    assert steps[-1]["thread_id"] == claim["thread_id"]
    failed = get(client, "CLM-1002")
    assert (failed["status"], failed["failures"]) == ("left_for_handler", 2)
    run = client.get("/api/runs/run-1").json()
    assert run["status"] == "finished"
    assert run["summary"]["left_for_handler"] == ["CLM-1002"]


def test_a_lone_claim_still_rate_limited_goes_on_to_the_finish(client, monkeypatch):
    only_waiting("CLM-1001")
    with_models(monkeypatch, {"CLM-1001": endless(ModelRateLimitError("Slow down"))})
    lines = dispatch("run-1", 3)
    assert lines == ["CLM-1001  still in progress: ModelRateLimitError: Slow down"]
    run = client.get("/api/runs/run-1").json()
    assert (run["status"], run["summary"]["in_progress"]) == ("finished", ["CLM-1001"])


def test_a_dispatch_with_nothing_to_work_finishes(client):
    only_waiting()
    assert dispatch("run-1", 3) == []
    run = client.get("/api/runs/run-1").json()
    assert (run["status"], run["claims"]) == ("finished", [])
    assert run["summary"]["approved"] == 0


def test_the_backend_out_of_reach_stops_the_dispatch(client, monkeypatch):
    only_waiting("CLM-1001")

    def unreachable(claim_id, run_id):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(claim_agent, "work_claim", unreachable)
    with pytest.raises(httpx.ConnectError):
        dispatch("run-1", 3)
    assert client.get("/api/runs/run-1").json()["status"] == "running"


def test_a_run_stopped_while_its_agent_works_starts_no_more_claims(client, monkeypatch):
    only_waiting("CLM-1001", "CLM-1002", "CLM-1003")
    worked = []
    take_on = stand_in(client, worked)

    def work_claim(claim_id, run_id):
        body = {"reason": "The agent stopped answering"}
        client.post(f"/api/runs/{run_id}/stop", json=body)
        return take_on(claim_id, run_id)

    monkeypatch.setattr(claim_agent, "work_claim", work_claim)
    records.dispatch("run-1", concurrency=1)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert len(worked) == 1
    run = client.get("/api/runs/run-1").json()
    assert (run["status"], run["stopped_because"]) == (
        "stopped",
        "The agent stopped answering",
    )


def stop_run_1(client):
    client.post("/api/runs/run-1/stop", json={"reason": "No."})


def test_a_claim_under_way_when_its_run_is_stopped_is_left_for_the_next_dispatch(
    client, monkeypatch
):
    only_waiting("CLM-1001")
    model = during(lambda: stop_run_1(client), [call("get_claim"), APPROVE_1001])
    models = {"CLM-1001": model}
    with_models(monkeypatch, models)
    records.dispatch("run-1", concurrency=1)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert len(model.received) == 1
    left = get(client, "CLM-1001")
    assert (left["status"], left["failures"]) == ("in_progress", 0)

    models["CLM-1001"] = stub(APPROVE_1001)
    dispatch("run-2", 1)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["thread_id"]) == ("decided", left["thread_id"])
    assert tool_calls(client, "CLM-1001").count("get_claim") == 1


def test_a_claim_that_fails_once_its_run_is_stopped_isnt_tried_again(
    client, monkeypatch
):
    only_waiting("CLM-1001")
    model = during(lambda: stop_run_1(client), [RuntimeError("Down"), APPROVE_1001])
    with_models(monkeypatch, {"CLM-1001": model})
    records.dispatch("run-1", concurrency=1)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert len(model.received) == 1
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failures"]) == ("waiting", 1)


BY_DANA = "Dana Whitfield cancelled the dispatch"


def cancel_run_1(client):
    client.post("/api/dispatches/run-1/cancel", headers=DANA)


def ended(client):
    run = client.get("/api/runs/run-1").json()
    return run["status"], run["stopped_because"]


def test_a_cancelled_dispatch_lets_go_of_its_claims_for_the_next(client, monkeypatch):
    only_waiting("CLM-1001", "CLM-1002")
    model = during(lambda: cancel_run_1(client), [call("get_claim"), APPROVE_1001])
    models = {"CLM-1001": model}
    with_models(monkeypatch, models)
    records.dispatch("run-1", concurrency=1)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert len(model.received) == 1
    left = get(client, "CLM-1001")
    assert (left["status"], left["failures"]) == ("in_progress", 0)
    assert get(client, "CLM-1002")["status"] == "waiting"
    assert ended(client) == ("stopped", BY_DANA)

    models |= {"CLM-1001": stub(APPROVE_1001), "CLM-1002": stub(DECLINE_1002)}
    dispatch("run-2", 1)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["thread_id"]) == ("decided", left["thread_id"])
    assert get(client, "CLM-1002")["status"] == "decided"


def test_a_claim_that_fails_once_its_dispatch_is_cancelled_isnt_tried_again(
    client, monkeypatch
):
    only_waiting("CLM-1001")
    model = during(lambda: cancel_run_1(client), [RuntimeError("Down"), APPROVE_1001])
    with_models(monkeypatch, {"CLM-1001": model})
    records.dispatch("run-1", concurrency=1)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert len(model.received) == 1
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failures"]) == ("waiting", 1)
    assert ended(client) == ("stopped", BY_DANA)


def test_a_dispatch_cancelled_before_its_claims_are_listed_starts_none(
    client, monkeypatch
):
    only_waiting("CLM-1001", "CLM-1002")
    worked = []
    monkeypatch.setattr(claim_agent, "work_claim", stand_in(client, worked))
    records.dispatch("run-1")
    cancel_run_1(client)
    assert ask("work_run", run_id="run-1") == ACCEPTED
    until_done()
    assert worked == []
    assert ended(client) == ("stopped", BY_DANA)


def copy_decision(claim_id, decision, payout):
    if decision == "approve":
        return stub(approve(claim_id, payout))
    return stub(decided(decision, payout))


def test_an_evaluation_works_only_its_copies(client, monkeypatch):
    queue = client.get("/api/claims").json()
    answers = {
        "CLM-1007-E1": ("decline", 0.0),
        "CLM-1015-E1": ("approve", 1500.0),  # held for a sign-off nobody gives
        "CLM-1017-E1": ("refer", 0.0),
        "CLM-1020-E1": ("approve", 200.0),
        "CLM-1021-E1": ("decline", 0.0),
    }
    with_models(
        monkeypatch,
        {copy: copy_decision(copy, *answer) for copy, answer in answers.items()},
    )

    lines = evaluate("eval-1", "evaluation", True, 5)

    assert len(lines) == 5
    run = client.get("/api/runs/eval-1").json()
    assert (run["kind"], run["status"]) == ("evaluation", "finished")
    assert [c["claim_id"] for c in run["claims"]] == list(answers)
    statuses = {c["claim_id"]: c["status"] for c in run["claims"]}
    assert statuses["CLM-1015-E1"] == "awaiting_sign_off"
    assert set(statuses.values()) == {"decided", "awaiting_sign_off"}
    assert run["summary"]["in_progress"] == []
    assert run["summary"]["left_for_handler"] == []
    held = saved(get(client, "CLM-1015-E1"))
    assert held.values
    assert (held.next, held.interrupts) == ((), ())

    assert client.get("/api/claims").json() == queue
    assert all(tool_calls(client, c["claim_id"]) == [] for c in queue)
    assert client.get("/api/dispatches/latest", headers=DANA).json() is None

    monkeypatch.setattr(claim_agent, "work_claim", stand_in(client, []))
    dispatch("run-2", 25)
    listed = [c["claim_id"] for c in client.get("/api/runs/run-2").json()["claims"]]
    assert sorted(listed) == [c["claim_id"] for c in queue]


LIMITED = ModelRateLimitError("Too many tokens, please wait")
COPIES = [f"CLM-{n}-E1" for n in (1007, 1015, 1017, 1020, 1021)]


def limited(times):
    """A model that's rate limited this many times, and then refers its claim."""
    return stub(*[LIMITED] * times, decided("refer"))


def test_an_evaluation_carries_on_with_the_claims_left_rate_limited(
    client, monkeypatch
):
    """One at a time, on their own threads, and each is judged once it's decided."""
    tries, now, most, judged = Counter(), [0], [0], []
    lock = threading.Lock()
    with_models(monkeypatch, {copy: limited(3) for copy in COPIES})
    work_claim = claim_agent.work_claim

    def counting(claim_id, run_id):
        with lock:
            tries[claim_id] += 1
            left = tries[claim_id] > dispatcher.RETRY.max_attempts
            now[0] += left
            most[0] = max(most[0], now[0])
        try:
            time.sleep(0.02)
            return work_claim(claim_id, run_id)
        finally:
            with lock:
                now[0] -= left

    monkeypatch.setattr(claim_agent, "work_claim", counting)
    monkeypatch.setattr(api, "judge_claim", judged.append)

    evaluate("eval-1", "evaluation", True, 5)

    run = client.get("/api/runs/eval-1").json()
    assert run["status"] == "finished"
    assert {c["status"] for c in run["claims"]} == {"decided"}
    assert run["summary"]["in_progress"] == []
    assert (most[0], sorted(judged)) == (1, COPIES)
    for copy in COPIES:
        assert get(client, copy)["failures"] == 0
        steps = client.get(f"/api/claims/{copy}/steps", headers=DANA).json()
        assert len({step["thread_id"] for step in steps}) == 1


def test_an_evaluation_leaves_a_claim_that_waiting_doesnt_help(
    client, monkeypatch, no_wait
):
    models = {copy: limited(0) for copy in COPIES}
    models[COPIES[1]] = endless(LIMITED)
    with_models(monkeypatch, models)

    lines = evaluate("eval-1", "evaluation", True, 5)

    line = f"{COPIES[1]}  still in progress: ModelRateLimitError: {LIMITED}"
    assert line in lines
    assert no_wait == [15.0, 30.0, 60.0]
    assert len(models[COPIES[1]].received) == 3 + 4
    run = client.get("/api/runs/eval-1").json()
    assert (run["status"], run["summary"]["in_progress"]) == ("finished", [COPIES[1]])


def test_a_claim_that_gets_through_starts_the_waits_afresh(
    client, monkeypatch, no_wait
):
    models = {copy: limited(0) for copy in COPIES}
    models[COPIES[0]], models[COPIES[1]] = limited(3 + 2), limited(3)
    with_models(monkeypatch, models)
    evaluate("eval-1", "evaluation", True, 5)
    assert no_wait == [15.0, 15.0]
    run = client.get("/api/runs/eval-1").json()
    assert run["summary"]["in_progress"] == []


def test_an_evaluation_stopped_while_it_waits_works_no_more_claims(client, monkeypatch):
    model = endless(LIMITED)
    with_models(monkeypatch, dict.fromkeys(COPIES, model))
    stop = {"reason": "No."}
    monkeypatch.setattr(
        dispatcher,
        "sleep",
        lambda _: client.post("/api/runs/eval-1/stop", json=stop),
    )
    with pytest.raises(Exception, match="409 Conflict"):  # A stopped run's finish.
        evaluate("eval-1", "evaluation", True, 5)
    assert len(model.received) == 5 * 3 + 1


def deciding(client):
    """Refer each claim to a handler, in place of the claim agent."""

    def work_claim(claim_id, run_id):
        start(client, claim_id)
        records.decide(client, claim_id, "refer", 0.0)
        return f"{claim_id}  decided"

    return work_claim


def test_an_evaluations_claims_are_judged_as_theyre_decided(client, monkeypatch):
    """At most five at once, beside the work, and all before the finish."""
    happened, now, most = [], [0], [0]
    lock = threading.Lock()
    finish_run = api.finish_run

    def judge_claim(claim_id):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.05)
        with lock:
            now[0] -= 1
            happened.append(claim_id)

    def finishing(run_id):
        happened.append("finish")
        return finish_run(run_id)

    monkeypatch.setattr(claim_agent, "work_claim", deciding(client))
    monkeypatch.setattr(api, "judge_claim", judge_claim)
    monkeypatch.setattr(api, "finish_run", finishing)
    evaluate("eval-1", "evaluation", False, 25)
    run = client.get("/api/runs/eval-1").json()
    assert sorted(happened[:-1]) == sorted(c["claim_id"] for c in run["claims"])
    assert happened[-1] == "finish"
    assert most[0] == 5


def test_a_claim_that_cant_be_judged_yet_doesnt_stop_its_evaluation(
    client, monkeypatch, capsys
):
    def unreachable(claim_id):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(claim_agent, "work_claim", deciding(client))
    monkeypatch.setattr(api, "judge_claim", unreachable)
    assert len(evaluate("eval-1", "evaluation", True, 5)) == 5
    assert client.get("/api/runs/eval-1").json()["status"] == "finished"
    line = "CLM-1007-E1  not judged yet: ConnectError: Connection refused"
    assert line in capsys.readouterr().out


def test_a_dispatchs_claims_arent_judged(client, monkeypatch):
    only_waiting("CLM-1001")
    judged = []
    monkeypatch.setattr(claim_agent, "work_claim", deciding(client))
    monkeypatch.setattr(api, "judge_claim", judged.append)
    dispatch("run-1", 1)
    assert get(client, "CLM-1001")["decision"] == "refer"
    assert judged == []


def chosen_models(monkeypatch, model):
    """Give the claim agents the stub model, noting the settings each asks for."""
    chosen = []

    def built(settings):
        chosen.append(settings)
        return model

    monkeypatch.setattr(harness, "model", built)
    return chosen


def keep_version_2(model, effort):
    version = {
        "version": 2,
        **prompts.publish("claim", "Version two's instructions.", "2", lambda: None),
        "model": model,
        "reasoning_effort": effort,
        "status": "kept",
        "proposed_from": 1,
        "created_at": "2026-12-07T09:00:00+00:00",
    }
    store.put("configurations", version)


def test_the_next_dispatch_works_on_a_newer_kept_version(client, monkeypatch):
    keep_version_2("deepseek.v3.2", "default")
    only_waiting("CLM-1001")
    model = stub(APPROVE_1001)
    chosen = chosen_models(monkeypatch, model)

    dispatch("run-1", 1)

    run = client.get("/api/runs/run-1").json()
    settings = {"model": "deepseek.v3.2", "reasoning_effort": "default"}
    assert run["version"] == 2
    assert {"model": run["model"], "reasoning_effort": run["reasoning_effort"]} == (
        settings
    )
    assert chosen == [settings]
    assert model.received[0][0].text.startswith("Version two's instructions.")
