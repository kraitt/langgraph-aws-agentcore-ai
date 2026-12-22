import json
import time
from threading import Lock
from typing import Any

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from api import db, judge, store
from api.models import Grade, ModelChoice
from api.tests import records
from api.tests.test_evaluations import HELD_OUT_TINY, decide, evaluation
from api.tests.tokens import DANA

REAL_ASK = judge.ask  # The tests' conftest stands in for it; one test calls it.
HANDLER = {
    "decision": "approve",
    "payout": 420.0,
    "reason": "The flight was canceled and the costs are covered.",
    "reference": "Section 3, Trip Delay",
}
OPUS = ModelChoice(model="anthropic.claude-opus-4-6-v1", reasoning_effort="low")
AGENT = {
    "claim_id": "CLM-1001-E1",
    "decision": "approve",
    "reason": "Covered under trip delay.",
    "section": "Section 3, Trip Delay",
}


def reply(
    letter="B", grounds=True, section=False, tokens=(1000, 500), text=None
) -> judge.Reply:
    """Nova's reply, put together from its stream."""
    answer = {"grade": letter, "same_grounds": grounds, "same_section": section}
    return {
        "text": json.dumps(answer) if text is None else text,
        "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]},
    }


def streamed(*parts: str) -> list[dict[str, Any]]:
    """Nova's reply as boto3 gives ConverseStream's events: its reasoning, with braces
    of its own, then its text in parts, then its tokens."""
    thought = {"reasoningContent": {"text": "Is it {the same}?"}}
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": thought}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"signature": "s"}}},
        {"contentBlockStop": {"contentBlockIndex": 0}},
        *(
            {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"text": part}}}
            for part in parts
        ),
        {"contentBlockStop": {"contentBlockIndex": 1}},
        {"messageStop": {"stopReason": "end_turn"}},
        {
            "metadata": {
                "usage": {"inputTokens": 1000, "outputTokens": 500},
                "metrics": {"latencyMs": 1},
            }
        },
    ]


class Bedrock:
    """Stands in for boto3's client for Bedrock, which has ConverseStream alone: keeps
    each request and streams the reply."""

    def __init__(self, events: list[dict[str, Any]]):
        self.asked: list[dict[str, Any]] = []
        self.events = events

    def converse_stream(self, **kwargs):
        self.asked.append(kwargs)
        return {"stream": iter(self.events)}


TIMED_OUT = ReadTimeoutError(endpoint_url="bedrock")
THROTTLED = ClientError({"Error": {"Code": "ThrottlingException"}}, "ConverseStream")


def finish(client, run_id="eval-1"):
    return client.post(f"/api/runs/{run_id}/finish")


def scored(client, run_id="eval-1"):
    return client.get(f"/api/evaluations/{run_id}", headers=DANA).json()


@pytest.mark.parametrize(
    ("letter", "score"), [("F", 0.0), ("C", 1.0), ("B", 2.0), ("A", 3.0)]
)
def test_each_letter_has_its_score_and_the_checks_are_1_or_0(
    monkeypatch, letter, score
):
    monkeypatch.setattr(judge, "ask", lambda handler, agent, chosen: reply(letter))
    assert judge.grade(HANDLER, AGENT, judge.FIRST) == Grade(
        score=score,
        letter=letter,
        same_grounds=1.0,
        same_section=0.0,
        cost=0.00155,
    )


def test_every_model_allowed_has_the_price_our_records_show():
    assert {
        model: (prices["inputTokens"], prices["outputTokens"])
        for model, prices in judge.PRICES.items()
    } == {
        m["model"]: (m["input_price"], m["output_price"])
        for m in db.load("models.json")
    }


def test_a_grade_costs_what_its_own_judge_charges(monkeypatch):
    monkeypatch.setattr(judge, "ask", lambda handler, agent, chosen: reply())
    graded = judge.grade(HANDLER, AGENT, OPUS)
    assert graded
    assert graded.cost == pytest.approx((1000 * 5.5 + 500 * 27.5) / 1_000_000)


@pytest.mark.parametrize("effort", ["low", "medium"])
def test_a_judge_with_an_effort_is_sent_it_with_room_to_think(monkeypatch, effort):
    """What it thinks counts towards the limit, which would cut its answer short."""
    bedrock = Bedrock(streamed('{"grade": "B"}'))
    monkeypatch.setattr(judge, "client", lambda: bedrock)
    REAL_ASK(HANDLER, AGENT, ModelChoice(model=OPUS.model, reasoning_effort=effort))
    [call] = bedrock.asked
    assert call["modelId"] == "anthropic.claude-opus-4-6-v1"
    assert call["additionalModelRequestFields"] == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": effort},
    }
    assert call["inferenceConfig"] == {"maxTokens": 4000}


def test_a_grade_s_cost_counts_the_cached_tokens():
    """Bedrock leaves them out of the input tokens: 10 fresh, 400 written to the cache,
    100 read from it and 200 out."""
    usage = {
        "inputTokens": 10,
        "outputTokens": 200,
        "totalTokens": 710,
        "cacheWriteInputTokens": 400,
        "cacheReadInputTokens": 100,
    }
    assert judge.cost(usage, judge.NOVA) == pytest.approx(0.0006305)


def test_words_around_the_json_are_passed_over(monkeypatch):
    text = '```json\n{"grade": "A", "same_grounds": true, "same_section": true}\n```'
    monkeypatch.setattr(judge, "ask", lambda handler, agent, chosen: reply(text=text))
    graded = judge.grade(HANDLER, AGENT, judge.FIRST)
    assert graded
    assert (graded.letter, graded.same_section) == ("A", 1.0)


@pytest.mark.parametrize(
    "text",
    ["", "A clear B.", '{"grade": "B"}', '{"grade": "D", "same_grounds": true}'],
    ids=["empty", "no JSON", "no checks", "no such grade"],
)
def test_a_reply_that_cant_be_read_leaves_the_claim_not_graded(monkeypatch, text):
    monkeypatch.setattr(judge, "ask", lambda handler, agent, chosen: reply(text=text))
    assert judge.grade(HANDLER, AGENT, judge.FIRST) is None


def test_a_grade_is_read_from_nova_s_stream_past_its_reasoning(monkeypatch):
    parts = ['{"grade": "A", "same_gr', 'ounds": true, ', '"same_section": false}']
    bedrock = Bedrock(streamed(*parts))
    monkeypatch.setattr(judge, "client", lambda: bedrock)
    monkeypatch.setattr(judge, "ask", REAL_ASK)
    assert judge.grade(HANDLER, AGENT, judge.FIRST) == Grade(
        score=3.0, letter="A", same_grounds=1.0, same_section=0.0, cost=0.00155
    )


def test_nova_is_asked_the_labs_three_questions_once(monkeypatch):
    bedrock = Bedrock(streamed('{"grade": "B"}'))
    monkeypatch.setattr(judge, "client", lambda: bedrock)
    assert REAL_ASK(HANDLER, AGENT, judge.FIRST) == {
        "text": '{"grade": "B"}',
        "usage": {"inputTokens": 1000, "outputTokens": 500},
    }

    [call] = bedrock.asked
    assert call["modelId"] == "global.amazon.nova-2-lite-v1:0"
    assert call["inferenceConfig"] == {"maxTokens": 1000}
    assert "additionalModelRequestFields" not in call
    [system] = call["system"]
    for text in [*judge.RUBRIC.values(), "- same_grounds: ", "- same_section: "]:
        assert text in system["text"]
    [message] = call["messages"]
    assert json.loads(message["content"][0]["text"]) == {
        "handler": {
            "decision": "approve",
            "reason": HANDLER["reason"],
            "reference": "Section 3, Trip Delay",
        },
        "agent": {
            "decision": "approve",
            "rationale": AGENT["reason"],
            "section": "Section 3, Trip Delay",
        },
    }


def test_a_throttled_call_is_tried_again_and_each_try_has_45_seconds():
    settings = judge.client().meta.config
    assert settings.retries == {"mode": "standard", "total_max_attempts": 5}
    assert settings.read_timeout == 45


def test_the_judge_has_60_seconds_for_an_evaluation():
    assert judge.LONGEST == 60


def play(client, monkeypatch, answers):
    """Decide the first three tiny copies, leave two for a handler undecided, and
    finish with Nova's answer for each copy it's asked about."""
    asked = []

    def ask(handler, agent, chosen):
        asked.append(agent["claim_id"])
        answer = answers[agent["claim_id"]]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(judge, "ask", ask)
    evaluation(client)
    for original in HELD_OUT_TINY[:3]:
        decide(client, f"{original}-E1", "refer", 0.0)
    for original in HELD_OUT_TINY[3:]:
        records.change_claim(f"{original}-E1", status="left_for_handler", failures=2)
    assert finish(client).status_code == 200
    return asked


def test_undecided_copies_are_fs_and_a_failed_call_is_left_out(client, monkeypatch):
    first, second, third = (f"{original}-E1" for original in HELD_OUT_TINY[:3])
    asked = play(
        client,
        monkeypatch,
        {
            first: THROTTLED,
            second: reply("A", tokens=(40, 20)),
            third: reply("C", tokens=(80, 40)),
        },
    )
    assert sorted(asked) == sorted([first, second, third])
    found = scored(client)
    grades = {c["claim_id"]: c["grade"] for c in found["claims"]}
    assert grades[first] is None
    assert grades[second]["letter"] == "A"
    assert grades[third]["letter"] == "C"
    for undecided in HELD_OUT_TINY[3:]:
        assert grades[f"{undecided}-E1"] == {
            "score": 0.0,
            "letter": "F",
            "same_grounds": 0.0,
            "same_section": 0.0,
            "cost": 0.0,
        }
    assert found["measures"]["grade"] == pytest.approx((3.0 + 1.0 + 0 + 0) / 4)
    # 120 tokens in and 60 out, at Opus's $5.50 and $27.50 per million.
    assert found["judge_cost"] == pytest.approx(0.00231)
    assert found["cost"] == 0.0
    listed = client.get("/api/evaluations", headers=DANA).json()[0]
    assert listed["measures"]["grade"] == found["measures"]["grade"]
    assert listed["judge_cost"] == found["judge_cost"]


def have_judged(client, claim_id):
    return client.post(f"/api/claims/{claim_id}/judging")


def test_the_judges_cost_adds_up_while_an_evaluation_runs(client, monkeypatch):
    """The agent has each claim judged once it's decided, and is told nothing back. The
    finish asks only about the claims left."""
    asked = []

    def ask(handler, agent, chosen):
        asked.append(agent["claim_id"])
        return reply("A", tokens=(40, 20))

    monkeypatch.setattr(judge, "ask", ask)
    evaluation(client)
    first, second, third = (f"{original}-E1" for original in HELD_OUT_TINY[:3])
    costs = [scored(client)["judge_cost"]]
    for claim_id in [first, second]:
        decide(client, claim_id, "refer", 0.0)
        judged = have_judged(client, claim_id)
        assert (judged.status_code, judged.content) == (204, b"")
        costs.append(scored(client)["judge_cost"])
    # 40 tokens in and 20 out, at Opus's $5.50 and $27.50 per million.
    assert costs == pytest.approx([0.0, 0.00077, 0.00154])
    found = scored(client)
    assert (found["status"], found["measures"]["grade"]) == ("running", 3.0)

    assert have_judged(client, first).status_code == 204
    assert asked == [first, second]

    decide(client, third, "refer", 0.0)
    assert finish(client).status_code == 200
    assert asked == [first, second, third]
    assert scored(client)["judge_cost"] == pytest.approx(0.00231)


def test_a_claim_the_judge_cant_grade_yet_is_graded_at_the_finish(client, monkeypatch):
    answers = [THROTTLED, reply("B")]

    def ask(handler, agent, chosen):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(judge, "ask", ask)
    evaluation(client)
    claim_id = f"{HELD_OUT_TINY[0]}-E1"
    decide(client, claim_id, "refer", 0.0)
    assert have_judged(client, claim_id).status_code == 204
    assert scored(client)["claims"][0]["grade"] is None
    finish(client)
    assert scored(client)["claims"][0]["grade"]["letter"] == "B"


def test_only_a_running_evaluations_decided_claims_are_judged(client):
    evaluation(client)
    first, second = (f"{original}-E1" for original in HELD_OUT_TINY[:2])
    decide(client, first, "refer", 0.0)
    refusals = {
        "CLM-1001": "Claim CLM-1001 is not a copy for an evaluation",
        second: f"Claim {second} is not decided",
    }
    for claim_id, why in refusals.items():
        refused = have_judged(client, claim_id)
        assert (refused.status_code, refused.json()["detail"]) == (409, why)
    client.post("/api/runs/eval-1/stop", json={"reason": "No."})
    refused = have_judged(client, first)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Run eval-1 is stopped",
    )


def test_an_evaluation_with_no_graded_claims_has_no_grade(client, monkeypatch):
    def timed_out(handler, agent, chosen):
        raise TIMED_OUT

    monkeypatch.setattr(judge, "ask", timed_out)
    evaluation(client)
    for original in HELD_OUT_TINY:
        decide(client, f"{original}-E1", "refer", 0.0)
    finish(client)
    found = scored(client)
    assert found["measures"]["grade"] is None
    assert {claim["grade"] for claim in found["claims"]} == {None}
    assert found["judge_cost"] == 0.0


def test_25_claims_are_graded_5_at_once(client, monkeypatch):
    """Bedrock throttles more, and finishing can't take long."""
    asked, going, most, lock = [], 0, 0, Lock()

    def slow(handler, agent, chosen):
        nonlocal going, most
        with lock:
            asked.append(agent["claim_id"])
            going += 1
            most = max(most, going)
        time.sleep(0.1)
        with lock:
            going -= 1
        return reply()

    monkeypatch.setattr(judge, "ask", slow)
    run = evaluation(client, tiny=False, n=25)
    for claim in run["claims"]:
        decide(client, claim["claim_id"], "refer", 0.0)
    assert finish(client).status_code == 200
    found = scored(client)
    assert len(asked) == len(set(asked)) == 25
    assert most == 5
    assert [claim["grade"]["letter"] for claim in found["claims"]] == ["B"] * 25


def test_claims_not_graded_in_time_are_left_out(monkeypatch):
    """The first five answer in time, the next five are cut short, and the rest are
    never asked about."""
    asked = []

    def slow(handler, agent, chosen):
        asked.append(agent["claim_id"])
        time.sleep(0.3)
        return reply()

    monkeypatch.setattr(judge, "ask", slow)
    monkeypatch.setattr(judge, "LONGEST", 0.45)
    pairs = [(HANDLER, {**AGENT, "claim_id": number}) for number in range(15)]
    began = time.monotonic()
    graded = judge.grade_all(pairs, judge.FIRST)
    assert time.monotonic() - began < 0.6
    assert [grade is not None for grade in graded] == [True] * 5 + [False] * 10
    time.sleep(0.3)
    assert sorted(asked) == list(range(10))


JUDGE = "/api/settings/judge"


def choose(client, chosen=OPUS, headers=DANA):
    return client.put(JUDGE, json=chosen.model_dump(), headers=headers)


def test_an_evaluation_is_graded_by_the_judge_it_started_with(client, monkeypatch):
    asked = []

    def ask(handler, agent, chosen):
        asked.append(chosen)
        return reply()

    monkeypatch.setattr(judge, "ask", ask)
    evaluation(client)
    assert choose(client, judge.FIRST).status_code == 200
    evaluation(client, "eval-2")
    for run in ["E1", "E2"]:
        decide(client, f"{HELD_OUT_TINY[0]}-{run}", "refer", 0.0)
    finish(client)
    finish(client, "eval-2")
    assert asked == [OPUS, judge.FIRST]
    assert scored(client)["judge"] == OPUS.model_dump()
    assert scored(client, "eval-2")["judge"] == judge.FIRST.model_dump()


def test_an_evaluation_from_before_the_judge_could_be_chosen_had_nova(client):
    evaluation(client)
    run = store.found("runs", "Run", run_id="eval-1")
    store.put("runs", {k: v for k, v in run.items() if k != "judge"})
    assert scored(client)["judge"] == judge.FIRST.model_dump()


def test_the_deployed_app_may_ask_every_model_allowed():
    policy = db.DATA.parent / "cdk" / "policies" / "api_policy.json"
    asking = [
        resource
        for statement in json.loads(policy.read_text(encoding="utf-8"))["Statement"]
        if statement["Action"] == "bedrock:InvokeModelWithResponseStream"
        for resource in statement["Resource"]
    ]
    for model in judge.PRICES:
        name = model.removeprefix("global.")
        assert f"arn:aws:bedrock:*::foundation-model/{name}" in asking
        if name != model:
            assert f"arn:aws:bedrock:*:*:inference-profile/{model}" in asking
