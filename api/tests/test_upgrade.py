"""An install from before the prompts were in Bedrock, moved by the deploy."""

import json

import pytest

from api import db, prompts, publishing, store, upgrade
from api.tests.prompt_library import Refused, shipped
from api.tests.tokens import DANA

NOVA = {"model": "global.amazon.nova-2-lite-v1:0", "reasoning_effort": "default"}


def before(texts, statuses=None):
    """Records as version 18 held them, with the text in them."""
    for number, words in enumerate(texts, 1):
        status = (statuses or {}).get(number, "kept")
        given = {"version": number, "instructions": words, "created_at": "2026-12-01"}
        more = {"proposed_from": number - 1, "reason": "R"} if number > 1 else {}
        store.put("configurations", {**given, **NOVA, "status": status, **more})
    recipe = {"version": 1, "recipe": shipped("recipe"), "created_at": "2026-12-01"}
    store.put("recipes", recipe)
    store.put("schema_version", {"id": "undercover", "version": 18})


def versions(client):
    return client.get("/api/configuration/versions", headers=DANA).json()


def test_the_text_moves_and_the_records_stay(client, library):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "thread-1"})
    before([shipped("claim"), "Two.", "Three."], {3: "rolled_back"})
    upgrade.run()
    assert db.version() == db.VERSION
    found = versions(client)
    assert [(v["version"], v["status"], v["current"]) for v in found] == [
        (3, "rolled_back", False),
        (2, "kept", True),
        (1, "kept", False),
    ]
    assert [v["instructions"] for v in found] == ["Three.", "Two.", shipped("claim")]
    assert list(library["claim"].versions) == [1, 2, 3]
    assert list(library["recipe"].versions) == [1]
    assert client.get("/api/claims/CLM-1001").json()["status"] == "in_progress"
    assert "Two." not in json.dumps(store.scan("configurations"))


def test_a_shipped_text_that_differs_doesnt_replace_the_one_in_use(client, library):
    before(["Their own first text."])
    upgrade.run()
    found = client.get("/api/configuration/current").json()
    assert (found["version"], found["instructions"]) == (1, "Their own first text.")


def test_with_more_texts_than_bedrock_holds_the_current_one_is_kept(client, library):
    tried = {number: "rolled_back" for number in range(3, 15)}
    before([shipped("claim"), *(f"Text {n}." for n in range(2, 15))], tried)
    upgrade.run()
    assert len(library["claim"].versions) == publishing.MOST
    texts = {v["version"]: v["instructions"] for v in versions(client)}
    assert texts[2] == "Text 2."
    assert texts[14] == "Text 14."
    assert [number for number, words in texts.items() if words is None] == [
        *range(8, 2, -1)
    ]


def test_a_waiting_proposal_still_waits(client, library):
    before([shipped("claim")])
    found = {
        "round_id": "round-1",
        "number": 1,
        "status": "waiting",
        "recipe_version": 1,
        "settings": db.first_settings(),
        "models": db.load("models.json"),
        "version_before": 1,
        "decisions": [
            {
                "tool": "propose_change",
                "args": {"instructions": "Rejected text.", **NOVA, "reason": "R"},
                "proposal_id": "p-0",
                "decision": "reject",
                "reason": "No.",
                "handler_id": "HND-01",
                "handler_name": "Dana Whitfield",
                "decided_at": "2026-12-01",
            }
        ],
        "proposal": {
            "tool": "propose_change",
            "args": {"instructions": "Waiting text.", **NOVA, "reason": "R"},
            "proposal_id": "p-1",
        },
        "runs": [],
        "started_by": "HND-01",
        "started_at": "2026-12-01",
        "heard_at": "2026-12-01",
        "revision": 3,
    }
    store.put("rounds", found)
    upgrade.run()
    shown = client.get("/api/rounds/round-1").json()
    assert shown["draft_changed"] is False
    assert {"kind": "added", "text": "Waiting text."} in shown["proposal_diff"]
    kept = json.dumps(store.scan("rounds"))
    assert "Waiting text." not in kept
    assert "Rejected text." not in kept


def test_a_move_that_fails_changes_no_record_and_can_be_run_again(client, library):
    before([shipped("claim"), "Two.", "Three."])
    published = []

    def refuse(operation):
        if operation == "POST versions":
            published.append(operation)
            if len(published) == 2:
                raise Refused(403, "AccessDeniedException")

    library.refuse = refuse
    with pytest.raises(Exception, match="AccessDenied"):
        upgrade.run()
    assert db.version() == 18
    assert store.found("configurations", "V", version=2)["instructions"] == "Two."
    upgrade.run()
    assert db.version() == db.VERSION
    assert [v["instructions"] for v in versions(client)][:2] == ["Three.", "Two."]
    assert list(library["claim"].versions) == [1, 2, 3]
    assert prompts.published("claim")[-1].ours
