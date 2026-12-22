import pytest
from boto3.dynamodb.conditions import Key

from agents.claims_agent import claim_agent
from agents.claims_agent.tests.asking import ACCEPTED, ask, until_done
from agents.claims_agent.tests.stubs import approve, call, costing, stub
from api import store
from api.tests.tokens import DANA

pytestmark = pytest.mark.usefixtures("runs")

APPROVE_1001 = approve(
    "CLM-1001",
    420.0,
    "The flight was canceled and the costs are covered.",
    "Section 3, Trip Delay",
)
APPROVE_1003 = approve(
    "CLM-1003",
    3750.0,
    "The emergency treatment is covered, less the deductible.",
    "Section 7, Emergency Medical",
)


def recorded(table, claim_id):
    found = store.query(table, Key("claim_id").eq(claim_id))
    return [{"run_id": None, **item} for item in found]


@pytest.fixture
def clock(monkeypatch):
    """A clock that moves 10 seconds each time it's read, and on when told to."""
    now = [0.0]

    def monotonic():
        now[0] += 10
        return now[0]

    monkeypatch.setattr(claim_agent, "monotonic", monotonic)
    return now


def test_each_model_call_is_recorded_with_its_tokens_cost_and_run(client):
    model = stub(
        costing(call("get_claim"), 1200, 40),
        costing(call("get_policy"), 1500, 35),
        costing(APPROVE_1001, 1900, 120),
    )
    claim_agent.work_claim("CLM-1001", "run-1", model)

    thread_id = client.get("/api/claims/CLM-1001").json()["thread_id"]
    calls = recorded("model_calls", "CLM-1001")
    assert [
        (c["thread_id"], c["run_id"], c["input_tokens"], c["output_tokens"])
        for c in calls
    ] == [
        (thread_id, "run-1", 0, 0),  # The security check's.
        (thread_id, "run-1", 1200, 40),
        (thread_id, "run-1", 1500, 35),
        (thread_id, "run-1", 1900, 120),
    ]
    # 4,600 tokens in at $0.30 a million and 195 out at $2.50.
    assert sum(c["cost"] for c in calls) == pytest.approx(0.0018675)


def test_a_reply_without_usage_records_none(client):
    claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    _, model_call = recorded("model_calls", "CLM-1001")
    assert (model_call["run_id"], model_call["input_tokens"], model_call["cost"]) == (
        None,
        0,
        0.0,
    )


def test_the_wait_for_a_sign_off_is_not_counted(client, clock):
    claim_agent.work_claim("CLM-1003", "run-1", stub(APPROVE_1003))
    assert client.get("/api/claims/CLM-1003").json()["status"] == "awaiting_sign_off"

    clock[0] += 3600
    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    assert ask("resume_claim", claim_id="CLM-1003") == ACCEPTED
    until_done()

    assert client.get("/api/claims/CLM-1003").json()["paid_amount"] == 3750.0
    times = recorded("work_times", "CLM-1003")
    assert [(t["run_id"], t["seconds"]) for t in times] == [("run-1", 10), (None, 10)]
    assert all(t["started_at"] for t in times)


def test_a_failed_attempt_records_its_calls_and_time_with_its_run(client, clock):
    failing = stub(
        costing(call("get_claim"), 1200, 40),
        RuntimeError("The model provider is unavailable"),
    )
    line = claim_agent.work_claim("CLM-1001", "run-1", failing)
    assert "failed, back in the queue" in line
    claim_agent.work_claim("CLM-1001", "run-2", stub(costing(APPROVE_1001, 1000, 40)))

    calls = recorded("model_calls", "CLM-1001")
    assert [(c["run_id"], c["cost"]) for c in calls] == [
        ("run-1", 0.0),  # The security check's, at the start of each attempt.
        ("run-1", pytest.approx(0.00046)),
        ("run-2", 0.0),
        ("run-2", pytest.approx(0.0004)),
    ]
    times = recorded("work_times", "CLM-1001")
    assert [t["run_id"] for t in times] == ["run-1", "run-2"]
    assert len({t["thread_id"] for t in times}) == 2


def test_model_calls_and_work_times_on_an_unknown_claim_are_not_found(client):
    model_call = {
        "thread_id": "t",
        "run_id": None,
        "input_tokens": 1,
        "output_tokens": 1,
        "cost": 0.001,
    }
    response = client.post("/api/claims/CLM-9999/model-calls", json=model_call)
    assert response.status_code == 404
    work_time = {"thread_id": "t", "run_id": None, "started_at": "x", "seconds": 1.5}
    response = client.post("/api/claims/CLM-9999/work-times", json=work_time)
    assert response.status_code == 404
