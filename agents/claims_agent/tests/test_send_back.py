"""A decision a handler sends back, with a note, and the agent working it again."""

import functools
import threading
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import HumanMessage

from agents.claims_agent import (
    api,
    claim_agent,
    dispatcher,
    harness,
    heartbeat,
    operations,
    tools,
)
from agents.claims_agent.tests.asking import ACCEPTED, ask, refusal, until_done
from agents.claims_agent.tests.stubs import approve, call, decide, screened, stub
from agents.claims_agent.tests.test_claim_agent import APPROVE_1003, get, saved, steps
from agents.claims_agent.tests.test_dispatcher import (
    only_waiting,
    stand_in,
    with_models,
)
from agents.claims_agent.tests.working import dispatch
from api.tests import records
from api.tests.tokens import DANA

LARGE = "CLM-1003"
NOTE = "Please check the deductible again."
WITHIN = approve(LARGE, 900.0)


def send_back(client, note=NOTE):
    path = f"/api/claims/{LARGE}/send-back"
    sent = client.post(path, json={"note": note}, headers=DANA)
    assert sent.status_code == 200
    return sent.json()


@pytest.fixture
def sent_back(client):
    """CLM-1003, approved over the limit and sent back with a note."""
    claim_agent.work_claim(LARGE, None, stub(APPROVE_1003))
    return send_back(client)


def heard_minutes_ago(minutes):
    heard_at = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
    records.change_claim(LARGE, heard_at=heard_at)


def resume(monkeypatch, model):
    """Ask the agent to resume the claim, on a stub model, and wait for its work."""
    monkeypatch.setattr(harness, "model", lambda settings: model)
    answer = ask("resume_claim", claim_id=LARGE)
    until_done()
    return answer


def told(model, call_number=0):
    """The last message from a person that the model was sent in a call."""
    people = [m for m in model.received[call_number] if isinstance(m, HumanMessage)]
    return people[-1].text


def dispatched(client, run_id, monkeypatch, model):
    """Run a dispatch with only this claim to work, and say which claims it worked."""
    only_waiting(LARGE)
    with_models(monkeypatch, {LARGE: model})
    dispatch(run_id, 1)
    return [c["claim_id"] for c in client.get(f"/api/runs/{run_id}").json()["claims"]]


@pytest.mark.usefixtures("sent_back")
def test_the_model_gets_the_note_and_a_new_decision_within_the_limit_is_paid(
    client, monkeypatch
):
    model = stub(WITHIN)
    assert resume(monkeypatch, model) == ACCEPTED

    for part in ["Dana Whitfield", NOTE, "$3,750.00", "policy wording", "refer"]:
        assert part in told(model)
    claim = get(client, LARGE)
    assert (claim["status"], claim["payout"], claim["paid_amount"]) == (
        "decided",
        900.0,
        900.0,
    )
    thread = saved(claim)
    assert (thread.next, thread.values["model_calls"]) == ((), 1)
    assert "send_back" in [step["kind"] for step in steps(client, LARGE)]


@pytest.mark.usefixtures("sent_back")
def test_the_new_approval_needs_a_calculation_of_its_own(client, monkeypatch):
    model = stub(decide("approve", 3750.0), WITHIN)
    resume(monkeypatch, model)
    refused = model.received[1][-1].text
    assert refused.startswith("Error: refused by the app: Claims manual section 14")
    assert get(client, LARGE)["paid_amount"] == 900.0


@pytest.mark.usefixtures("sent_back")
def test_a_new_decision_over_the_limit_waits_and_can_be_sent_back_again(
    client, monkeypatch
):
    resume(monkeypatch, stub(approve(LARGE, 1500.0)))
    claim = get(client, LARGE)
    assert (claim["status"], claim["payout"]) == ("awaiting_sign_off", 1500.0)
    assert len(saved(claim).interrupts) == 1

    send_back(client, "Still too much.")
    model = stub(WITHIN)
    resume(monkeypatch, model)
    assert "Still too much." in told(model)
    claim = get(client, LARGE)
    assert [k["payout"] for k in claim["sent_back"]] == [3750.0, 1500.0]
    assert claim["paid_amount"] == 900.0


def test_a_decision_sent_back_is_never_remembered(client, memory, monkeypatch):
    claim_agent.work_claim(LARGE, None, stub(APPROVE_1003))
    send_back(client)
    resume(monkeypatch, stub(WITHIN))
    assert len(memory.events) == 2
    assert "$900.00" in memory.texts()[1]


@pytest.mark.usefixtures("sent_back")
def test_a_resume_takes_the_claim_before_a_dispatch_can(client):
    heard = api.take_claim(LARGE, resuming=True)
    assert heard
    run = records.dispatch()
    line = dispatcher.work_claim({"claim_id": LARGE, "run_id": run["run_id"]})
    [said] = line["results"]
    assert said == f"{LARGE}  not worked: its resume is already working it"
    assert get(client, LARGE)["status"] == "in_progress"


@pytest.mark.usefixtures("sent_back")
def test_a_resume_at_the_same_moment_leaves_the_dispatch_nothing_to_take(
    client, monkeypatch
):
    take = api.take_claim

    def too_late(claim_id, resuming):
        assert take(claim_id, True)
        return take(claim_id, resuming)

    monkeypatch.setattr(api, "take_claim", too_late)
    model = stub()
    line = claim_agent.work_claim(LARGE, None, model)
    assert line.endswith("(already being worked)")
    assert (model.received, get(client, LARGE)["status"]) == ([], "in_progress")


@pytest.mark.usefixtures("sent_back")
def test_a_dispatch_takes_the_claim_before_a_resume_can(client, monkeypatch):
    api.take_claim(LARGE, resuming=False)
    being_worked = refusal(f"Claim {LARGE} is already being worked.")
    assert resume(monkeypatch, stub()) == being_worked


@pytest.mark.usefixtures("sent_back")
def test_a_dispatch_lists_a_sent_back_claim_among_the_waiting_ones(client, monkeypatch):
    monkeypatch.setattr(claim_agent, "work_claim", stand_in(client, []))
    dispatch("run-1", 25)
    queue = client.get("/api/claims").json()
    expected = [c["claim_id"] for c in sorted(queue, key=lambda c: c["submitted_on"])]
    run = client.get("/api/runs/run-1").json()
    assert [c["claim_id"] for c in run["claims"]] == expected


@pytest.mark.usefixtures("sent_back")
@pytest.mark.parametrize(("minutes", "worked"), [(4, []), (6, [LARGE])])
def test_a_dispatch_leaves_alone_a_claim_whose_resume_was_heard_from(
    client, monkeypatch, minutes, worked
):
    api.take_claim(LARGE, resuming=True)
    heard_minutes_ago(minutes)
    assert dispatched(client, "run-1", monkeypatch, stub(WITHIN)) == worked


@pytest.mark.usefixtures("sent_back")
def test_the_next_dispatch_works_a_send_back_the_agent_never_received(
    client, monkeypatch
):
    model = stub(WITHIN)
    assert dispatched(client, "run-1", monkeypatch, model) == [LARGE]
    assert NOTE in told(model)
    assert get(client, LARGE)["paid_amount"] == 900.0


@pytest.mark.usefixtures("sent_back")
def test_the_next_dispatch_works_a_resume_that_stopped_with_its_thread_paused(
    client, monkeypatch
):
    api.take_claim(LARGE, resuming=True)
    heard_minutes_ago(6)
    model = stub(WITHIN)
    assert dispatched(client, "run-1", monkeypatch, model) == [LARGE]
    assert NOTE in told(model)
    assert get(client, LARGE)["paid_amount"] == 900.0


@pytest.mark.usefixtures("sent_back")
def test_a_failed_attempt_starts_afresh_with_the_note(client, monkeypatch):
    before = get(client, LARGE)
    resume(monkeypatch, stub(RuntimeError("The model provider is unavailable")))
    failed = get(client, LARGE)
    assert (failed["status"], failed["failures"]) == ("waiting", 1)

    model, checker = stub(call("get_claim"), WITHIN), stub(screened(False))
    claim_agent.work_claim(LARGE, None, model, checker)
    assert told(model).startswith(f"Please work claim {LARGE}.")
    assert NOTE in told(model)
    claim = get(client, LARGE)
    assert claim["thread_id"] != before["thread_id"]
    assert claim["paid_amount"] == 900.0
    # The note isn't the customer's, so neither the check nor get_claim shows it.
    [[_, read]] = checker.received
    assert NOTE not in read.text
    assert NOTE not in model.received[1][-1].text


def test_the_text_of_a_claim_leaves_out_what_was_sent_back(sent_back):
    assert NOTE not in tools.claim_text(sent_back)


@pytest.mark.parametrize("moment", ["before the pause", "before the route"])
def test_a_send_back_before_the_pause_is_saved_goes_to_the_next_dispatch(
    client, before_the_pause, monkeypatch, moment
):
    if moment == "before the pause":
        before_the_pause(lambda: send_back(client))
    else:
        request = api.request

        def sent_back_at_once(method, path, body=None):
            response = request(method, path, body)
            if path == f"/api/claims/{LARGE}/decision":
                send_back(client)
                monkeypatch.setattr(api, "request", request)
            return response

        monkeypatch.setattr(api, "request", sent_back_at_once)
    first = stub(APPROVE_1003)
    line = claim_agent.work_claim(LARGE, None, first)
    assert line == f"{LARGE}  sent back"
    claim = get(client, LARGE)
    assert (claim["status"], claim["failures"]) == ("sent_back", 0)
    assert len(saved(claim).interrupts) == 1

    model = stub(WITHIN)
    assert dispatched(client, "run-1", monkeypatch, model) == [LARGE]
    assert NOTE in told(model)
    assert get(client, LARGE)["paid_amount"] == 900.0


def test_a_send_back_after_the_agent_stopped_before_its_pause_is_worked(
    client, before_the_pause, monkeypatch
):
    def stop():
        raise KeyboardInterrupt

    before_the_pause(stop)
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim(LARGE, None, stub(APPROVE_1003))
    send_back(client)
    isnt_paused = refusal(f"Claim {LARGE} isn't paused.")
    assert resume(monkeypatch, stub()) == isnt_paused
    model = stub(WITHIN)
    dispatched(client, "run-1", monkeypatch, model)
    assert NOTE in told(model)
    assert get(client, LARGE)["paid_amount"] == 900.0


@pytest.mark.parametrize("moment", ["as it pauses", "as it finishes"])
def test_an_agent_leaves_a_claim_sent_back_and_taken_meanwhile(
    client, before_the_pause, monkeypatch, moment
):
    """The first agent's work has just paused when another takes the claim."""
    record = api.record_work_time

    def take():
        assert api.take_claim(LARGE, resuming=True)

    def sent_back():
        send_back(client)
        if moment == "as it pauses":
            take()

    def recorded(*args):
        record(*args)
        if moment == "as it finishes":
            take()

    before_the_pause(sent_back)
    monkeypatch.setattr(api, "record_work_time", recorded)
    claim_agent.work_claim(LARGE, None, stub(APPROVE_1003))
    claim = get(client, LARGE)
    assert (claim["status"], claim["failures"]) == ("in_progress", 0)
    assert len(saved(claim).interrupts) == 1


@pytest.mark.usefixtures("sent_back")
def test_a_resume_tells_the_app_while_it_works(client, monkeypatch):
    quick = functools.partial(heartbeat.telling, every=0.01)
    monkeypatch.setattr(operations, "telling", quick)
    hear, heard, waits = api.hear_from_claim, threading.Event(), []

    def noted(claim_id):
        hear(claim_id)
        heard.set()

    monkeypatch.setattr(api, "hear_from_claim", noted)
    monkeypatch.setattr(
        claim_agent, "work_claim", lambda *_: waits.append(heard.wait(5))
    )
    resume(monkeypatch, stub())
    assert waits == [True]
    assert get(client, LARGE)["held"]
