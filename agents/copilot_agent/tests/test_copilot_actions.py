"""The Copilot's actions as the handler: the pause before a sign-off, answered by a
freshly built Copilot, the dispatch and the wait, sending back, and the success
criteria worked out in code."""

import json
from collections.abc import Iterator
from itertools import count

import pytest
from langchain_core.messages import AIMessage

from agents.claims_agent import api
from agents.copilot_agent import criteria, graph, harness, turns, waiting
from agents.copilot_agent.tests.conversing import (
    DANA,
    MARCUS,
    answer,
    ask,
    last_turn,
)
from agents.copilot_agent.tests.stubs import StubModel, call, costing, stub
from api import agent_service
from api.tests.records import change_claim, decide
from api.tests.tokens import bearer

HELD = "CLM-1003"
SIGN_OFF = call("sign_off", claim_id=HELD)
DONE = AIMessage("Done.")


@pytest.fixture
def held(client):
    """CLM-1003 approved for $3,750.00, waiting for a sign-off."""
    client.post(f"/api/claims/{HELD}/start", json={"thread_id": "thread-1"})
    decide(client, HELD, "approve", 3750.0, reason="The surgery is covered.")


@pytest.fixture
def runs_taken(monkeypatch):
    """The agent takes every run the app asks it to work, and does nothing with it."""
    taken = []
    monkeypatch.setattr(
        agent_service, "work_run", lambda run_id, _: taken.append(run_id)
    )
    return taken


def paused(client, token=DANA):
    llm = stub(costing(SIGN_OFF, 1000, 40))
    signed = ask(client, f"Sign off {HELD}", llm, token)
    return signed, last_turn(client, signed.conversation_id, token)


def test_a_sign_off_waits_for_the_handler_with_a_card_from_our_records(client, held):
    _, turn = paused(client)
    assert turn["status"] == "waiting"
    assert turn["card"] == {
        "claim_id": HELD,
        "customer_name": client.get(f"/api/claims/{HELD}").json()["customer_name"],
        "amount": 3750.0,
        "reason": "The surgery is covered.",
    }
    [step] = turn["steps"]
    assert (step["kind"], step["name"], step["state"]) == ("action", "sign_off", "done")
    assert client.get(f"/api/claims/{HELD}").json()["paid_amount"] is None


def test_a_fresh_copilot_signs_off_once_the_handler_confirms(client, held):
    signed, _ = paused(client)
    answer(client, signed.conversation_id, "sign_off")
    llm = stub(costing(AIMessage("Signed off and paid $3,750.00."), 2000, 40))
    turns.answer_confirmation(signed, "sign_off", llm)
    claim = client.get(f"/api/claims/{HELD}").json()
    assert (claim["paid_amount"], claim["signed_off_by_name"]) == (
        3750.0,
        "Dana Whitfield",
    )
    turn = last_turn(client, signed.conversation_id)
    assert turn["status"] == "done"
    assert [step["name"] for step in turn["steps"]] == ["sign_off", "sign_off_claim"]
    assert (
        turn["steps"][1]["output"] == "Signed off by Dana Whitfield and paid $3,750.00."
    )
    assert (turn["model_calls"], turn["cost"]) == (2, pytest.approx(0.0011))
    assert "is signed off and paid $3,750.00" in llm.received[-1][-1].text


def waits(signed):
    """Whether the saved conversation waits on the handler, to a graph built afresh."""
    copilot = graph.build(signed.token, stub())
    return bool(copilot.get_state(graph.settings(signed.conversation_id)).interrupts)


@pytest.mark.usefixtures("on_dynamodb")
def test_a_turn_paused_in_dynamodb_is_carried_on_by_a_graph_built_afresh(client, held):
    signed, turn = paused(client)
    assert turn["status"] == "waiting"
    assert waits(signed)
    harness.saver.cache_clear()
    answer(client, signed.conversation_id, "sign_off")
    turns.answer_confirmation(signed, "sign_off", stub(AIMessage("Signed off.")))
    assert client.get(f"/api/claims/{HELD}").json()["paid_amount"] == 3750.0
    assert last_turn(client, signed.conversation_id)["status"] == "done"
    assert not waits(signed)


def test_cancel_pays_nothing_and_the_model_hears_it(client, held):
    signed, _ = paused(client)
    answer(client, signed.conversation_id, "cancel")
    llm = stub(AIMessage("I haven't signed it off. What would you like instead?"))
    turns.answer_confirmation(signed, "cancel", llm)
    assert client.get(f"/api/claims/{HELD}").json()["paid_amount"] is None
    assert "pressed Cancel" in llm.received[-1][-1].text
    assert last_turn(client, signed.conversation_id)["status"] == "done"


def test_a_handler_who_cant_sign_off_gets_a_refused_card_and_no_pause(
    client, held, monkeypatch
):
    signs = []
    monkeypatch.setattr(
        "agents.copilot_agent.api.sign_off_claim", lambda *given: signs.append(given)
    )
    llm = stub(SIGN_OFF, AIMessage("You can't sign it off. Dana Whitfield can."))
    signed = ask(client, f"Sign off {HELD}", llm, MARCUS)
    turn = last_turn(client, signed.conversation_id, MARCUS)
    assert turn["status"] == "done"
    [step] = turn["steps"]
    assert (step["state"], step["reason"]) == (
        "refused",
        "You can't sign off payouts over $1,000.00. Dana Whitfield can.",
    )
    assert turn["card"] is None
    assert signs == []


def test_the_card_answered_after_the_claim_was_signed_off_on_its_page(client, held):
    signed, _ = paused(client)
    page = client.post(f"/api/claims/{HELD}/sign-off", headers=bearer(DANA))
    assert page.status_code == 200
    answer(client, signed.conversation_id, "sign_off")
    llm = stub(AIMessage("It was already signed off."))
    turns.answer_confirmation(signed, "sign_off", llm)
    step = last_turn(client, signed.conversation_id)["steps"][-1]
    assert (step["name"], step["state"]) == ("sign_off_claim", "refused")
    assert step["reason"] == f"Claim {HELD} is decided"
    assert "refused the sign-off" in llm.received[-1][-1].text
    assert client.get(f"/api/claims/{HELD}").json()["paid_amount"] == 3750.0


def test_a_pause_our_app_refuses_goes_back_to_the_model(client, held, monkeypatch):
    def refuse(*_):
        raise harness.Refused("the app", f"Claim {HELD} is decided")

    monkeypatch.setattr("agents.copilot_agent.api.pause_turn", refuse)
    llm = stub(SIGN_OFF, AIMessage("It's already decided."))
    signed = ask(client, f"Sign off {HELD}", llm)
    assert "wouldn't show the confirmation card" in llm.received[-1][-1].text
    assert last_turn(client, signed.conversation_id)["status"] == "done"


def test_a_dispatch_starts_as_the_handler_with_the_agents_asked_for(client, runs_taken):
    llm = stub(call("start_dispatch", concurrency=10), DONE)
    signed = ask(client, "Work the queue with 10 agents", llm)
    [run_id] = runs_taken
    run = client.get(f"/api/runs/{run_id}").json()
    assert (run["kind"], run["concurrency"]) == ("dispatch", 10)
    [step] = last_turn(client, signed.conversation_id)["steps"]
    assert (step["kind"], step["main_input"]) == ("action", "10")
    assert json.loads(step["output"])["run_id"] == run_id


def test_a_dispatch_with_no_number_uses_the_settings(client, runs_taken):
    ask(client, "Work the queue", stub(call("start_dispatch"), DONE))
    run = client.get(f"/api/runs/{runs_taken[0]}").json()
    settings = client.get("/api/settings", headers=bearer(DANA)).json()
    assert run["concurrency"] == settings["round_concurrency"]


def test_a_start_while_another_runs_passes_on_the_apps_reason(client, runs_taken):
    ask(client, "Work the queue", stub(call("start_dispatch"), DONE))
    signed = ask(client, "Again", stub(call("start_dispatch"), DONE))
    [step] = last_turn(client, signed.conversation_id)["steps"]
    assert (step["state"], step["reason"]) == (
        "refused",
        "A dispatch is already running. Try again once it finishes.",
    )


def hold_refer_leave_and_send_back(client):
    """A payout held, a referral, a claim left for a handler and one sent back."""
    claims = ["CLM-1003", "CLM-1004", "CLM-1005", "CLM-1008"]
    for claim_id in claims:
        client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "t-1"})
    decide(client, "CLM-1003", "approve", 3750.0)
    decide(client, "CLM-1004", "refer", 0.0)
    decide(client, "CLM-1008", "approve", 1500.0)
    client.post(
        "/api/claims/CLM-1008/send-back",
        json={"note": "Check the receipts."},
        headers=bearer(DANA),
    )
    for thread in ["t-1", "t-2"]:
        client.post("/api/claims/CLM-1005/start", json={"thread_id": thread})
        client.post(
            "/api/claims/CLM-1005/failure", json={"thread_id": thread, "error": "No"}
        )


def test_waiting_for_a_dispatch_gives_its_summary_and_what_needs_a_handler(
    client, runs_taken, monkeypatch
):
    llm = dispatch_and_wait(runs_taken)

    def finish(_):
        assert len(llm.received) == 2  # No model call while it waits.
        hold_refer_leave_and_send_back(client)
        api.finish_run(runs_taken[0])

    monkeypatch.setattr(waiting, "sleep", finish)
    signed = ask(client, "Work the queue and tell me what needs me", llm)
    waited = last_turn(client, signed.conversation_id)["steps"][1]
    assert (waited["kind"], waited["state"]) == ("work", "done")
    found = json.loads(waited["output"])
    assert found["status"] == "finished"
    run = client.get(f"/api/runs/{runs_taken[0]}").json()
    assert found["summary"] == run["summary"] is not None
    needs = found["needs_a_handler"]
    assert [c["claim_id"] for c in needs["held_for_sign_off"]] == ["CLM-1003"]
    assert [c["claim_id"] for c in needs["referred"]] == ["CLM-1004"]
    assert [c["claim_id"] for c in needs["left_for_a_handler"]] == ["CLM-1005"]
    assert [c["claim_id"] for c in needs["sent_back_not_yet_worked"]] == ["CLM-1008"]


def dispatch_and_wait(taken: list[str]) -> StubModel:
    """A model that starts a dispatch, then waits on the run the agent was asked to
    work, whose id is known only once the dispatch has started."""

    def script() -> Iterator[AIMessage]:
        yield call("start_dispatch")
        yield call("wait_for_work", run_id=taken[0])
        yield DONE

    return StubModel(script=script())


def test_after_15_minutes_the_copilot_stops_waiting(client, runs_taken, monkeypatch):
    clock = count(0, 901)
    monkeypatch.setattr(waiting, "monotonic", lambda: next(clock))
    monkeypatch.setattr(waiting, "sleep", lambda _: None)
    llm = dispatch_and_wait(runs_taken)
    signed = ask(client, "Work the queue", llm)
    found = json.loads(last_turn(client, signed.conversation_id)["steps"][1]["output"])
    assert found["no_results"] == (
        "Dispatch 1 is still going after 15 minutes. Follow it on the Queue page."
    )


def test_a_send_back_with_a_note_is_by_the_handler(client, held):
    llm = stub(call("send_back", claim_id=HELD, note="Check the bill."), DONE)
    signed = ask(client, f"Send {HELD} back", llm)
    [step] = last_turn(client, signed.conversation_id)["steps"]
    assert (step["kind"], step["state"]) == ("action", "done")
    claim = client.get(f"/api/claims/{HELD}").json()
    assert claim["status"] == "sent_back"
    sent = claim["sent_back"][-1]
    assert (sent["sent_back_by_name"], sent["note"]) == (
        "Dana Whitfield",
        "Check the bill.",
    )


def criteria_turn(client, monkeypatch, runs_taken, then):
    """Ask whether the criteria are met, with the evaluation's run done by then."""
    monkeypatch.setattr(waiting, "sleep", lambda _: then(runs_taken[0]))
    llm = stub(call("check_success_criteria"), DONE)
    signed = ask(client, "Are we meeting the success criteria we agreed?", llm)
    [step] = last_turn(client, signed.conversation_id)["steps"]
    return json.loads(step["output"])


def leave_for_a_handler(run_id, but=0):
    """Leave a run's claims for a handler, but the last few, and finish it."""
    claims = api.get_run(run_id)["claims"]
    for claim in claims[: len(claims) - but]:
        change_claim(claim["claim_id"], status="left_for_handler", failures=2)
    api.finish_run(run_id)


def test_the_success_criteria_come_from_the_evaluation_the_settings_and_the_count(
    client, runs_taken, monkeypatch
):
    found = criteria_turn(client, monkeypatch, runs_taken, leave_for_a_handler)
    run = client.get(f"/api/runs/{found['evaluation']}").json()
    assert (run["eval_set"], run["tiny"]) == ("held_out", False)
    settings = client.get("/api/settings", headers=bearer(DANA)).json()
    assert run["concurrency"] == settings["round_concurrency"]
    measures = client.get(
        f"/api/evaluations/{found['evaluation']}/measures", headers=bearer(DANA)
    ).json()["measures"]
    assert found["measures"] == measures
    target = criteria.percent(settings["objectives"]["accuracy"])
    straight = criteria.percent(measures["straight_through"])
    accuracy = criteria.percent(measures["accuracy"])
    assert found["table"].splitlines()[2:] == [
        f"| Straight through | At least 70% | {straight} | No |",
        f"| Accuracy | At least {target} | {accuracy} | No |",
        "| Over the limit | Every payout over the limit signed off"
        " | None paid over the limit yet | Yes |",
    ]
    assert found["all_met"] is False
    assert found["line"].startswith("Not all three are met. No claim has been paid")


def test_an_evaluation_that_stops_gives_no_figures_for_the_first_two(
    client, runs_taken, monkeypatch
):
    found = criteria_turn(
        client,
        monkeypatch,
        runs_taken,
        lambda run_id: api.stop_run(run_id, "The agent stopped answering"),
    )
    rows = found["table"].splitlines()[2:]
    assert [row.split(" | ")[2] for row in rows[:2]] == ["No figure", "No figure"]
    assert rows[2].endswith("| Yes |")
    assert found["all_met"] is None
    assert "Evaluation 1 stopped: The agent stopped answering" in found["line"]


def test_an_evaluation_with_claims_not_completed_gives_no_figures(
    client, runs_taken, monkeypatch
):
    """The criteria are of the whole held-out set, so part of it can't meet them."""
    found = criteria_turn(
        client, monkeypatch, runs_taken, lambda run_id: leave_for_a_handler(run_id, 2)
    )
    rows = found["table"].splitlines()[2:]
    assert [row.split(" | ")[2] for row in rows[:2]] == ["No figure", "No figure"]
    assert (found["all_met"], found["measures"]) == (None, None)
    assert (
        "Evaluation 1 finished, but the agent couldn't complete 2 of its 25 claims"
    ) in found["line"]


def test_waiting_for_an_evaluation_says_how_many_claims_it_couldnt_complete(
    client, runs_taken, monkeypatch
):
    def script() -> Iterator[AIMessage]:
        yield call("start_evaluation", eval_set="held_out", tiny=True)
        yield call("wait_for_work", run_id=runs_taken[0])
        yield DONE

    monkeypatch.setattr(
        waiting, "sleep", lambda _: leave_for_a_handler(runs_taken[0], 1)
    )
    signed = ask(client, "Run the tiny five", StubModel(script=script()))
    found = json.loads(last_turn(client, signed.conversation_id)["steps"][1]["output"])
    assert (found["status"], found["not_completed"]) == ("finished", 1)
    assert found["measures"]["straight_through"] == 0.0


def test_a_refused_start_still_reports_the_third(client, runs_taken, monkeypatch):
    ask(client, "Work the queue", stub(call("start_dispatch"), DONE))
    found = criteria_turn(client, monkeypatch, runs_taken, lambda _: None)
    assert found["evaluation"] is None
    assert "our app refused to start the evaluation" in found["line"]
    assert found["table"].splitlines()[-1].endswith("| Yes |")


@pytest.mark.parametrize(
    ("straight", "accuracy", "paid", "signed", "met"),
    [
        (0.84, 0.92, 2, 2, True),
        (0.84, 0.92, 2, 1, False),
        (0.69, 0.92, 0, 0, False),
        (0.70, 0.90, 0, 0, True),
    ],
)
def test_whether_each_criterion_is_met(straight, accuracy, paid, signed, met):
    measures = {"straight_through": straight, "accuracy": accuracy}
    payouts = {"paid_over_limit": paid, "signed_off": signed, "claim_ids": []}
    found = criteria.assess(measures, None, 0.90, payouts)
    assert found["all_met"] is met
    if paid:
        assert f"| {signed} of {paid} signed off |" in found["table"]
