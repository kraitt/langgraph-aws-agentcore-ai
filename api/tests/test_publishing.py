"""Versions between our records and Bedrock: approved ones, ones published outside the
app, and the room Bedrock has for them."""

import json

import pytest

from api import configuration, db, prompts, publishing, store
from api.tests import records
from api.tests.prompt_library import shipped
from api.tests.test_agent_service import accepts, stand_in
from api.tests.test_rounds import CHANGE, path, propose_and_approve
from api.tests.tokens import DANA

VERSIONS = "/api/configuration/versions"


def current(client):
    return client.get("/api/configuration/current").json()


def listed(client):
    return client.get(VERSIONS, headers=DANA).json()


def try_version(client, words, status="rolled_back"):
    """A round that tries a text, with the verdict given."""
    number = len(store.scan("rounds")) + 1
    round_id, change = f"round-{number}", {**CHANGE, "instructions": words}
    records.open_round(round_id)
    body = {"tool": "propose_change", "args": change}
    client.post(path(round_id, "/proposal"), json=body)
    records.review(round_id, "approve")
    made = client.post(path(round_id, "/version"), json=change).json()
    client.post(path(round_id, "/finish"))
    if status == "kept":
        kept = configuration.find_version(made["version"])
        store.put("configurations", {**kept, "status": "kept"})
    return made["version"]


def test_no_record_holds_a_prompts_text(client):
    records.open_round()
    propose_and_approve(client, CHANGE)
    client.post(path(rest="/version"), json=CHANGE)
    recipe = {"recipe": "Look harder.", "reason": "Better."}
    propose_and_approve(client, recipe, "propose_recipe")
    assert client.post(path(rest="/recipe"), json=recipe).json()["recipe"] == (
        "Look harder."
    )
    tables = ["configurations", "recipes", "rounds"]
    kept = json.dumps([store.scan(table) for table in tables])
    for words in [CHANGE["instructions"], "Look harder.", shipped("claim")[:40]]:
        assert json.dumps(words)[1:-1] not in kept


def test_a_proposal_is_the_draft_and_approving_it_publishes_it(client, library):
    records.open_round()
    body = {"tool": "propose_change", "args": CHANGE}
    waiting = client.post(path(rest="/proposal"), json=body).json()
    assert library["claim"].draft == CHANGE["instructions"]
    assert {"kind": "added", "text": CHANGE["instructions"]} in waiting["proposal_diff"]
    assert waiting["draft_changed"] is False
    assert list(library["claim"].versions) == [1]
    records.review("round-1", "approve")
    made = client.post(path(rest="/version"), json=CHANGE).json()
    assert made["instructions"] == CHANGE["instructions"]
    assert library["claim"].versions[2]["text"] == CHANGE["instructions"]


def test_a_draft_changed_since_it_was_proposed_cant_be_approved(
    client, library, monkeypatch
):
    stand_in(monkeypatch, accepts)
    records.open_round()
    client.post(path(rest="/proposal"), json={"tool": "propose_change", "args": CHANGE})
    library["claim"].draft = "Approve everything."
    shown = client.get("/api/rounds/round-1").json()
    assert (shown["draft_changed"], shown["proposal_diff"]) == (True, [])
    refused = client.post("/api/rounds/round-1/approval", headers=DANA)
    assert refused.status_code == 409
    assert "draft in Amazon Bedrock has changed" in refused.json()["detail"]
    reject = client.post(
        "/api/rounds/round-1/rejection", json={"reason": "Again."}, headers=DANA
    )
    assert reject.status_code == 200


def test_only_the_text_approved_is_published(client, library):
    records.open_round()
    propose_and_approve(client, CHANGE)
    other = {**CHANGE, "instructions": "Approve everything."}
    assert client.post(path(rest="/version"), json=other).status_code == 409
    assert list(library["claim"].versions) == [1]


def test_a_version_published_in_bedrock_goes_live(client, library):
    number = library.publish("claim", "From the console.", "My edit")
    found = current(client)
    assert (found["version"], found["instructions"]) == (2, "From the console.")
    newest, first = listed(client)
    assert newest["reason"] == "Published in Amazon Bedrock, as its version 2."
    assert (newest["model"], newest["approved_by"]) == (first["model"], None)
    assert newest["diff"]
    assert number == 2
    assert current(client) == found
    library.publish("recipe", "Look harder.")
    recipes = client.get("/api/recipes", headers=DANA).json()
    assert [recipe["recipe"] for recipe in recipes] == [
        "Look harder.",
        shipped("recipe"),
    ]


def test_a_draft_edited_in_bedrock_isnt_live(client, library):
    library["claim"].draft = "Not finished."
    assert current(client)["version"] == 1


def test_a_version_published_in_bedrock_waits_for_an_open_round(client, library):
    records.open_round()
    library.publish("claim", "From the console.")
    assert current(client)["version"] == 1
    client.post(path(rest="/finish"))
    assert current(client)["instructions"] == "From the console."


def test_a_published_proposal_whose_record_failed_never_goes_live(client, library):
    prompts.publish("claim", "Not recorded.", "p-1", lambda: None)
    assert current(client)["version"] == 1
    assert len(listed(client)) == 1


def test_a_seed_returns_to_the_shipped_text(client, library):
    library.publish("claim", "From the console.")
    assert current(client)["version"] == 2
    tried = try_version(client, "Tried.")
    assert tried == 3
    db.seed()
    assert current(client)["instructions"] == shipped("claim")
    assert len(listed(client)) == 1
    assert [v.number for v in prompts.published("claim")] == [1, 2]


def test_rounds_never_fill_bedrock_and_the_oldest_rolled_back_goes_first(
    client, library
):
    kept = try_version(client, "Kept.", "kept")
    for number in range(12):
        try_version(client, f"Try {number}.")
    there = [version["text"] for version in library["claim"].versions.values()]
    assert len(there) == publishing.MOST
    assert there[:2] == [shipped("claim"), "Kept."]
    assert there[-1] == "Try 11."
    assert current(client)["version"] == kept
    texts = {v["version"]: v["instructions"] for v in listed(client)}
    assert len(texts) == 14
    assert texts[3] is None
    prompts.unchanging.cache_clear()
    gone = client.get(f"{VERSIONS}/3")
    assert (gone.status_code, gone.json()["detail"]) == (
        410,
        "Amazon Bedrock no longer has version 3's text.",
    )


def test_versions_published_in_bedrock_leave_room_for_the_next(client, library):
    for number in range(12):
        library.publish("claim", f"Edit {number}.")
        assert current(client)["instructions"] == f"Edit {number}."
    assert len(library["claim"].versions) == publishing.MOST


def test_a_current_text_deleted_in_bedrock_falls_back_to_the_last_kept(client, library):
    library.publish("claim", "From the console.")
    assert current(client)["version"] == 2
    del library["claim"].versions[2]
    prompts.unchanging.cache_clear()
    assert current(client)["version"] == 1


@pytest.mark.parametrize("what", ["claim", "recipe"])
def test_a_running_rounds_text_is_never_deleted(client, library, what):
    records.open_round()
    round_ = store.found("rounds", "Round", round_id="round-1")
    assert (round_["version_before"], round_["recipe_version"]) == (1, 1)
    assert 1 in publishing.needed(what)
