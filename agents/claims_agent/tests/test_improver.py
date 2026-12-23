import itertools

import pytest
from boto3.dynamodb.conditions import Key
from langchain_core.messages import AIMessage, ToolMessage
from starlette.testclient import TestClient

from agents.claims_agent import api, claim_agent, entrypoint, harness, improver
from agents.claims_agent.tests.asking import until_done
from agents.claims_agent.tests.stubs import costing, during, endless, stub
from agents.claims_agent.tests.stubs import decide as decided
from agents.claims_agent.tests.working import evaluate
from api import agent_service, judge, store
from api.models import Grade
from api.tests import records
from api.tests.test_evaluations import decide
from api.tests.tokens import DANA

CHANGE = {
    "instructions": "Read the policy wording's section before you decide.",
    "model": harness.NOVA,
    "reasoning_effort": harness.DEFAULT_EFFORT,
    "reason": "Most mistakes missed the section.",
}
# As a round keeps it: the text is the prompt's draft in Bedrock.
RECORDED = {k: v for k, v in CHANGE.items() if k != "instructions"}
RECIPE = {
    "recipe": "1. Call read_results.\n2. Fix the worst claim.",
    "reason": "Shorter.",
}
GRADE = Grade(score=2.0, letter="B", same_grounds=1.0, same_section=1.0, cost=0.001)


IDS = itertools.count(1)


def call(name, **args):
    """A reply that calls one tool, with an id of its own."""
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": f"{name}-{next(IDS)}"}],
    )


@pytest.fixture
def graded(monkeypatch):
    """The judge's stand-in grades every claim a B."""
    monkeypatch.setattr(judge, "grade", lambda handler, agent, chosen: GRADE)


def handlers_decision(copy_id):
    original = store.found("claims", "Claim", claim_id=copy_id)["copy_of"]
    return store.found("handler_decisions", "Decision", claim_id=original)["data"]


def stand_in(client, monkeypatch, cost=0.0, first=None):
    """Claim agents that decline every claim on version 1 and decide as the handler did
    on later versions, at a cost for each claim. first runs before the first claim."""
    worked = []

    def work_claim(claim_id, run_id):
        if first and not worked:
            first()
        worked.append(claim_id)
        version = client.get(f"/api/runs/{run_id}").json()["version"]
        expected = handlers_decision(claim_id)
        right = (expected["decision"], expected["payout"])
        decide(client, claim_id, *(right if version > 1 else ("decline", 0.0)))
        usage = {"input_tokens": 1, "output_tokens": 1, "cost": cost}
        call_body = {"thread_id": "thread-1", "run_id": run_id, **usage}
        client.post(f"/api/claims/{claim_id}/model-calls", json=call_body)
        return f"{claim_id}  decided"

    monkeypatch.setattr(claim_agent, "work_claim", work_claim)
    return worked


def change_settings(client, **values):
    settings = client.get("/api/settings", headers=DANA).json()
    body = {k: v for k, v in settings.items() if k != "changes"} | values
    assert client.put("/api/settings", json=body, headers=DANA).status_code == 200


def round_runs(round_id):
    runs = [run for run in store.scan("runs") if run.get("round_id") == round_id]
    return [
        (run["version"], run["eval_set"], run["status"])
        for run in sorted(runs, key=lambda run: run["number"])
    ]


@pytest.fixture
def asked(monkeypatch):
    """The app asks the agent's own AgentCore app."""
    monkeypatch.setattr(agent_service, "agent", lambda: TestClient(entrypoint.app))


def start_round(client):
    """Start a round as Dana, through the app."""
    response = client.post("/api/rounds", headers=DANA)
    assert response.status_code == 202, response.text
    return response.json()["round_id"]


def review(client, round_id, decision, reason=None):
    """Approve or reject a proposal as Dana, through the app."""
    path = f"/api/rounds/{round_id}/{decision}"
    body = {"reason": reason} if reason else None
    response = client.post(path, json=body, headers=DANA)
    assert response.status_code == 200, response.text


def get_round(client, round_id):
    return client.get(f"/api/rounds/{round_id}").json()


def work(round_id):
    """The improver's first stretch on a round, without the first evaluations."""
    found = api.call("GET", f"/api/rounds/{round_id}")
    agent, settings = improver.build(found), improver.config(found)
    harness.ask(agent, improver.REQUEST, settings)
    improver.settle(round_id, agent, settings)
    return agent, settings


@pytest.mark.usefixtures("asked")
def test_a_whole_round_from_the_first_evaluations_to_the_recipe(
    client, monkeypatch, graded
):
    stand_in(client, monkeypatch)
    llm = stub(
        call("read_results"),
        call("propose_change", **{**CHANGE, "reason": "First try."}),
        call("propose_change", **CHANGE),
        call("run_evaluation"),
        call("propose_recipe", **RECIPE),
        AIMessage("The round is done."),
    )
    monkeypatch.setattr(improver, "model", lambda: llm)

    round_id = start_round(client)
    until_done()
    assert round_runs(round_id) == [
        (1, "evaluation", "finished"),
        (1, "held_out", "finished"),
        (1, "held_out", "finished"),
    ]
    waiting = get_round(client, round_id)
    assert (waiting["status"], waiting["proposal"]["tool"]) == (
        "waiting",
        "propose_change",
    )
    assert waiting["stage"] == "A change waiting for approval"

    reason = "Say which section, but keep the instructions short."
    review(client, round_id, "rejection", reason)
    until_done()
    found = get_round(client, round_id)
    assert found["decisions"][0]["reason"] == reason
    assert found["decisions"][0]["handler_name"] == "Dana Whitfield"
    rejected = [m for m in llm.received[2] if isinstance(m, ToolMessage)][-1]
    assert reason in rejected.text
    assert (found["status"], found["proposal"]["args"]) == ("waiting", RECORDED)

    review(client, round_id, "approval")
    until_done()
    assert round_runs(round_id)[3:] == [
        (2, "evaluation", "finished"),
        (2, "held_out", "finished"),
        (2, "held_out", "finished"),
    ]
    found = get_round(client, round_id)
    assert (found["version_tried"], found["verdict"]) == (2, "kept")
    assert client.get("/api/configuration/current").json()["version"] == 2
    assert (found["status"], found["proposal"]["tool"]) == ("waiting", "propose_recipe")

    review(client, round_id, "approval")
    until_done()
    found = get_round(client, round_id)
    assert found["status"] == "finished"
    assert [d["decision"] for d in found["decisions"]] == [
        "reject",
        "approve",
        "approve",
    ]
    assert client.get("/api/recipes", headers=DANA).json()[0]["version"] == 2
    assert llm.bound[-1]["parallel_tool_calls"] is False

    # The dispatcher saved nothing into the improver's thread.
    settings = improver.config(found)
    history = list(improver.build(found).get_state_history(settings))
    assert history
    assert all("results" not in state.values for state in history)
    assert all("run_id" not in state.values for state in history)


def test_a_change_to_a_model_not_allowed_goes_back_to_the_improver(client, monkeypatch):
    llm = stub(
        call("propose_change", **{**CHANGE, "model": "openai/gpt-7"}),
        call("propose_change", **CHANGE),
    )
    monkeypatch.setattr(improver, "model", lambda: llm)
    records.open_round("round-1")
    work("round-1")
    refused = [m for m in llm.received[1] if isinstance(m, ToolMessage)][-1]
    assert "openai/gpt-7 at default isn't allowed" in refused.text
    found = get_round(client, "round-1")
    assert (found["status"], found["proposal"]["args"]) == ("waiting", RECORDED)
    assert len(client.get("/api/configuration/versions", headers=DANA).json()) == 1


def test_a_round_waiting_for_approval_survives_a_restart(client, monkeypatch):
    monkeypatch.setattr(
        improver, "model", lambda: stub(call("propose_change", **CHANGE))
    )
    records.open_round("round-1")
    work("round-1")

    later = stub(AIMessage("Version 2 is saved; that's all for now."))
    monkeypatch.setattr(improver, "model", lambda: later)
    improver.carry_on("round-1", records.review("round-1", "approve"))
    saved = [m for m in later.received[0] if isinstance(m, ToolMessage)][-1]
    assert saved.text == "Saved as version 2. Run the evaluation next."
    found = get_round(client, "round-1")
    assert (found["status"], found["version_tried"]) == ("finished", 2)


@pytest.mark.usefixtures("asked")
def test_a_round_stopped_during_its_evaluations_stops_its_work(client, monkeypatch):
    change_settings(client, round_concurrency=1)

    def stop():
        [found] = client.get("/api/rounds", headers=DANA).json()
        client.post(f"/api/rounds/{found['round_id']}/stop", headers=DANA)

    worked = stand_in(client, monkeypatch, first=stop)
    llm = endless(call("read_results"))
    monkeypatch.setattr(improver, "model", lambda: llm)

    round_id = start_round(client)
    until_done()
    assert len(worked) == 1
    assert round_runs(round_id) == [(1, "evaluation", "stopped")]
    assert llm.received == []
    found = get_round(client, round_id)
    assert (found["status"], found["stopped_by"]) == ("stopped", "HND-01")
    assert client.get("/api/configuration/current").json()["version"] == 1


@pytest.mark.usefixtures("asked")
def test_a_round_stopped_partway_through_a_claim_works_it_no_further(
    client, monkeypatch
):
    change_settings(client, round_concurrency=1)

    def stop():
        [found] = client.get("/api/rounds", headers=DANA).json()
        client.post(f"/api/rounds/{found['round_id']}/stop", headers=DANA)

    llm = during(stop, itertools.repeat(call("get_claim")))
    monkeypatch.setattr(harness, "model", lambda *args, **kwargs: llm)

    round_id = start_round(client)
    until_done()
    assert len(llm.received) == 1
    assert round_runs(round_id) == [(1, "evaluation", "stopped")]
    [run_id] = store.found("rounds", "Round", round_id=round_id)["runs"]
    claims = client.get(f"/api/runs/{run_id}").json()["claims"]
    assert [claim["status"] for claim in claims] == ["in_progress"] + ["waiting"] * 24


@pytest.mark.usefixtures("asked")
def test_a_round_that_spends_its_limit_partway_through_a_claim_finishes_it(
    client, monkeypatch, graded
):
    change_settings(client, round_concurrency=1, round_spending_limit=0.001)
    replies = [call("get_claim"), decided("decline")]
    llm = stub(*(costing(reply, 1000, 1000) for reply in replies))
    monkeypatch.setattr(harness, "model", lambda *args, **kwargs: llm)

    round_id = start_round(client)
    until_done()
    assert len(llm.received) == 2
    run_id = store.found("rounds", "Round", round_id=round_id)["runs"][0]
    claims = client.get(f"/api/runs/{run_id}").json()["claims"]
    assert [claim["status"] for claim in claims] == ["decided"] + ["waiting"] * 24


def test_the_improver_makes_one_tool_call_at_a_time_and_at_most_20_model_calls(
    client, monkeypatch
):
    llm = endless(costing(call("read_results"), 1000, 40))
    monkeypatch.setattr(improver, "model", lambda: llm)
    records.open_round("round-1")
    work("round-1")
    assert len(llm.received) == 20
    assert all(bound["parallel_tool_calls"] is False for bound in llm.bound)
    calls = store.query("improver_calls", Key("round_id").eq("round-1"))
    totals = (
        len(calls),
        sum(call["input_tokens"] for call in calls),
        sum(call["output_tokens"] for call in calls),
    )
    assert totals == (20, 20000, 800)
    found = get_round(client, "round-1")
    assert found["cost"] == pytest.approx(0.008)
    assert (found["status"], found["version_tried"]) == ("finished", None)


def test_the_improvers_work_is_on_the_rounds_thread_with_its_limit(client):
    records.open_round("round-1")
    found = api.call("GET", "/api/rounds/round-1")
    assert improver.config(found) == {
        "configurable": {"thread_id": "round-1"},
        "recursion_limit": improver.STEPS,
    }


def test_a_round_with_no_proposal_finishes_with_no_version_tried(client, monkeypatch):
    llm = stub(call("read_results"), AIMessage("Nothing to change this round."))
    monkeypatch.setattr(improver, "model", lambda: llm)
    records.open_round("round-1")
    work("round-1")
    found = get_round(client, "round-1")
    assert (found["status"], found["version_tried"]) == ("finished", None)


def test_a_round_whose_first_evaluations_are_cut_short_finishes_with_no_version(
    client, monkeypatch, graded
):
    change_settings(client, round_concurrency=1, round_spending_limit=0.005)
    worked = stand_in(client, monkeypatch, cost=0.01)
    llm = endless(call("read_results"))
    monkeypatch.setattr(improver, "model", lambda: llm)
    records.open_round("round-1")
    improver.start("round-1")
    assert len(worked) == 1
    assert [status for _, _, status in round_runs("round-1")] == ["stopped"] * 3
    found = get_round(client, "round-1")
    assert (found["status"], found["version_tried"]) == ("finished", None)
    assert llm.received == []


def approve_and_carry_on(round_id):
    improver.carry_on(round_id, records.review(round_id, "approve"))


def tool_results(llm):
    return [m.text for m in llm.received[-1] if isinstance(m, ToolMessage)]


def test_an_evaluation_the_round_cant_afford_is_refused_and_rolled_back(
    client, monkeypatch, graded
):
    stand_in(client, monkeypatch, cost=0.01)
    evaluate("eval-0", "evaluation", True, 5)  # $0.01 a claim, and $0.001 to grade it
    change_settings(client, round_spending_limit=0.05)
    llm = stub(
        call("propose_change", **CHANGE),
        call("run_evaluation"),
        call("propose_change", **CHANGE),
        AIMessage("That's all."),
    )
    monkeypatch.setattr(improver, "model", lambda: llm)
    records.open_round("round-1")
    work("round-1")
    approve_and_carry_on("round-1")
    refused = [m for m in llm.received[2] if isinstance(m, ToolMessage)][-1]
    # 75 claims on Nova, at 2.5 / 16.5 of what they cost on Sonnet, the seed's model.
    assert refused.text.startswith("Refused: the evaluations could cost about $0.1250")
    assert refused.text.endswith("The version is rolled back.")
    approve_and_carry_on("round-1")
    assert tool_results(llm)[-1] == "Error 409: Round 1 has tried a version"
    found = get_round(client, "round-1")
    assert (found["status"], found["verdict"]) == ("finished", "rolled_back")


def test_a_round_stopped_during_its_versions_evaluations_makes_no_more_calls(
    client, monkeypatch, graded
):
    change_settings(client, round_concurrency=1)
    stop = lambda: client.post("/api/rounds/round-1/stop", headers=DANA)  # noqa: E731
    worked = stand_in(client, monkeypatch, first=stop)
    llm = stub(call("propose_change", **CHANGE), call("run_evaluation"))
    monkeypatch.setattr(improver, "model", lambda: llm)
    records.open_round("round-1")
    work("round-1")
    approve_and_carry_on("round-1")
    assert len(worked) == 1
    assert len(llm.received) == 2
    assert round_runs("round-1") == [(2, "evaluation", "stopped")]
    found = get_round(client, "round-1")
    assert (found["status"], found["verdict"]) == ("stopped", "rolled_back")
    assert client.get("/api/configuration/current").json()["version"] == 1


def test_the_improver_works_on_nova(monkeypatch):
    built = []
    monkeypatch.setattr(
        harness, "model", lambda settings, timeout: built.append((settings, timeout))
    )
    improver.model()
    assert built == [({"model": harness.NOVA, "reasoning_effort": "default"}, 300)]
