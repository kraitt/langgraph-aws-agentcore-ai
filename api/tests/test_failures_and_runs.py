import pytest

from api.tests import records
from api.tests.records import dispatch
from api.tests.tokens import DANA


def start(client, claim_id="CLM-1001", thread_id="thread-1"):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})


def fail(
    client,
    claim_id="CLM-1001",
    error="ReadTimeout: the model took too long",
    thread_id="thread-1",
):
    return client.post(
        f"/api/claims/{claim_id}/failure",
        json={"thread_id": thread_id, "error": error},
    )


def test_a_first_failure_puts_the_claim_back_in_the_queue(client):
    start(client)
    claim = fail(client).json()
    assert claim["status"] == "waiting"
    assert claim["failures"] == 1
    steps = client.get("/api/claims/CLM-1001/steps", headers=DANA).json()
    assert [(s["kind"], s["content"]) for s in steps] == [
        ("error", "ReadTimeout: the model took too long")
    ]


def test_a_second_failure_leaves_the_claim_for_a_handler(client):
    start(client, thread_id="run-1")
    fail(client, error="ReadTimeout", thread_id="run-1")
    start(client, thread_id="run-2")
    claim = fail(client, error="APIError", thread_id="run-2").json()
    assert claim["status"] == "left_for_handler"
    assert claim["failures"] == 2
    assert start(client).status_code == 409
    steps = client.get("/api/claims/CLM-1001/steps", headers=DANA).json()
    assert [s["content"] for s in steps] == ["ReadTimeout", "APIError"]


def test_a_worker_that_lost_the_claim_cannot_fail_it(client):
    start(client, thread_id="old")
    start(client, thread_id="new")
    response = fail(client, thread_id="old")
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is not being worked on old"
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "in_progress"
    assert claim["failures"] == 0


@pytest.mark.parametrize("status", ["waiting", "decided", "awaiting_sign_off"])
def test_only_a_claim_in_progress_can_fail(client, status):
    if status != "waiting":
        start(client, "CLM-1003")
        payout = 420.0 if status == "decided" else 1500.0
        records.decide(client, "CLM-1003", "approve", payout)
    assert fail(client, "CLM-1003").status_code == 409
    claim = client.get("/api/claims/CLM-1003").json()
    assert claim["status"] == status
    assert claim["failures"] == 0


def test_failing_an_unknown_claim(client):
    assert fail(client, claim_id="CLM-9999").status_code == 404


def test_claims_list_their_failures(client):
    assert {c["failures"] for c in client.get("/api/claims").json()} == {0}


def decide(client, claim_id, decision, payout, thread_id="thread-1"):
    start(client, claim_id, thread_id)
    records.decide(client, claim_id, decision, payout)


def model_call(client, claim_id, run_id, cost):
    body = {
        "thread_id": "thread-1",
        "run_id": run_id,
        "input_tokens": 1000,
        "output_tokens": 50,
        "cost": cost,
    }
    client.post(f"/api/claims/{claim_id}/model-calls", json=body)


def work_time(client, claim_id, run_id, started_at, seconds):
    body = {
        "thread_id": "thread-1",
        "run_id": run_id,
        "started_at": started_at,
        "seconds": seconds,
    }
    client.post(f"/api/claims/{claim_id}/work-times", json=body)


def test_a_dispatch_starts_running_with_its_settings(client):
    run = dispatch()
    assert run["kind"] == "dispatch"
    assert run["status"] == "running"
    assert (run["concurrency"], run["model"], run["reasoning_effort"]) == (
        3,
        "anthropic.claude-sonnet-4-6",
        "medium",
    )
    assert (run["claims"], run["cost"], run["summary"]) == ([], 0, None)
    assert run["finished_at"] is None


def test_a_run_records_its_claims_in_order(client):
    dispatch()
    claim_ids = ["CLM-1003", "CLM-1001", "CLM-1002"]
    run = client.put("/api/runs/run-1/claims", json={"claim_ids": claim_ids}).json()
    assert [c["claim_id"] for c in run["claims"]] == claim_ids
    assert {c["status"] for c in run["claims"]} == {"waiting"}
    unknown = {"claim_ids": ["CLM-1001", "CLM-9999"]}
    assert client.put("/api/runs/run-1/claims", json=unknown).status_code == 404


def test_an_unknown_run_is_not_found(client):
    assert client.get("/api/runs/run-9").status_code == 404
    claims = {"claim_ids": ["CLM-1001"]}
    assert client.put("/api/runs/run-9/claims", json=claims).status_code == 404
    assert client.post("/api/runs/run-9/finish").status_code == 404


def test_finish_builds_the_summary_from_the_records(client):
    dispatch()
    decide(client, "CLM-1001", "approve", 420.0)
    decide(client, "CLM-1002", "decline", 0.0)
    decide(client, "CLM-1003", "approve", 3750.0)
    decide(client, "CLM-1004", "refer", 0.0)
    start(client, "CLM-1005", "run-1")
    fail(client, "CLM-1005", thread_id="run-1")
    start(client, "CLM-1005", "run-2")
    fail(client, "CLM-1005", thread_id="run-2")
    start(client, "CLM-1006")
    claim_ids = [f"CLM-100{n}" for n in range(1, 7)]
    client.put("/api/runs/run-1/claims", json={"claim_ids": claim_ids})

    run = client.post("/api/runs/run-1/finish").json()
    assert run["status"] == "finished"
    assert run["finished_at"] is not None
    assert run["summary"] == {
        "approved": 2,
        "declined": 1,
        "referred": 1,
        "awaiting_sign_off": [{"claim_id": "CLM-1003", "payout": 3750.0}],
        "left_for_handler": ["CLM-1005"],
        "in_progress": ["CLM-1006"],
    }

    assert client.post("/api/runs/run-1/finish").status_code == 409
    again = client.put("/api/runs/run-1/claims", json={"claim_ids": []})
    assert again.status_code == 409
    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    assert client.get("/api/runs/run-1").json()["summary"] == run["summary"]


def test_a_run_reads_back_with_the_cost_and_time_of_its_own_work(client):
    dispatch()
    dispatch("run-2")
    decide(client, "CLM-1001", "approve", 420.0)
    client.put("/api/runs/run-1/claims", json={"claim_ids": ["CLM-1001", "CLM-1002"]})
    model_call(client, "CLM-1001", "run-1", 0.004)
    model_call(client, "CLM-1001", "run-1", 0.006)
    model_call(client, "CLM-1001", None, 0.5)
    model_call(client, "CLM-1001", "run-2", 0.7)
    work_time(client, "CLM-1001", "run-1", "2026-12-06T10:00:05+00:00", 20.5)
    work_time(client, "CLM-1001", "run-1", "2026-12-06T10:00:01+00:00", 10.0)
    work_time(client, "CLM-1001", None, "2026-12-06T09:00:00+00:00", 99.0)
    work_time(client, "CLM-1001", "run-2", "2026-12-06T08:00:00+00:00", 99.0)

    run = client.get("/api/runs/run-1").json()
    first, second = run["claims"]
    assert first["claim_id"] == "CLM-1001"
    assert (first["status"], first["decision"], first["payout"]) == (
        "decided",
        "approve",
        420.0,
    )
    assert first["cost"] == pytest.approx(0.01)
    assert first["seconds"] == 30.5
    assert first["started_at"] == "2026-12-06T10:00:01+00:00"
    assert (second["cost"], second["seconds"], second["started_at"]) == (0, 0, None)
    assert run["cost"] == pytest.approx(0.01)
    assert run["seconds"] == 30.5


def test_a_stopped_run_cant_be_finished(client):
    dispatch()
    client.post("/api/runs/run-1/stop", json={"reason": "No."})
    assert client.post("/api/runs/run-1/finish").status_code == 409


def test_the_latest_dispatch(client):
    assert client.get("/api/dispatches/latest", headers=DANA).json() is None
    dispatch("run-1")
    dispatch("run-2")
    assert (
        client.get("/api/dispatches/latest", headers=DANA).json()["run_id"] == "run-2"
    )
