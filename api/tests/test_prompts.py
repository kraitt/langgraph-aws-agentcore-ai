"""The prompts' text in Bedrock, as api/prompts.py reads and changes it."""

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException

from api import db, prompts, store
from api.tests.prompt_library import Refused, shipped


def no_room():
    raise AssertionError("There's room already")


def test_a_prompt_is_found_by_its_name_unless_the_deploy_gives_its_arn(monkeypatch):
    assert prompts.identifier("claim") == "CLAIMPROMP"
    prompts.identifier.cache_clear()
    arn = "arn:aws:bedrock:eu-west-2:123456789012:prompt/CLAIMPROMP"
    monkeypatch.setenv("UNDERCOVER_CLAIM_PROMPT", arn)
    assert prompts.identifier("claim") == arn
    assert prompts.read("claim", 1) == shipped("claim")


def test_with_no_prompts_it_says_to_deploy(library):
    library.prompts.clear()
    with pytest.raises(RuntimeError, match="no prompt undercover-claim.*cdk deploy"):
        prompts.identifier("claim")


def test_a_published_text_is_read_once(library):
    record = prompts.publish("claim", "Read the wording.", "p-1", lambda: None)
    assert record["prompt_version"] == 2
    before = library.calls.count("GET")
    assert [prompts.text("claim", record) for _ in range(3)] == [
        "Read the wording."
    ] * 3
    assert library.calls.count("GET") == before + 1


def test_publishing_the_same_proposal_again_publishes_nothing(library):
    first = prompts.publish("claim", "Read the wording.", "p-1", lambda: None)
    assert prompts.publish("claim", "Read the wording.", "p-1", no_room) == first
    assert list(library["claim"].versions) == [1, 2]


def test_a_text_that_is_gone_or_isnt_the_one_recorded_is_none(library):
    record = prompts.publish("claim", "Read the wording.", "p-1", lambda: None)
    other = {**record, "prompt_digest": prompts.digest("Another.")}
    assert prompts.text("claim", other) is None
    prompts.delete("claim", 2)
    prompts.delete("claim", 2)
    assert prompts.text("claim", record) is None
    assert prompts.text("claim", {"prompt_digest": record["prompt_digest"]}) is None


def test_a_text_bedrock_refuses_is_a_422(library):
    def refuse(operation):
        if operation == "PUT":
            raise Refused(400, "ValidationException")

    library.refuse = refuse
    with pytest.raises(HTTPException) as refused:
        prompts.draft("claim", "Hello {{")
    assert refused.value.status_code == 422
    with pytest.raises(HTTPException, match="no text"):
        prompts.draft("claim", " \n")


def test_a_seed_that_cant_reach_bedrock_leaves_the_records_as_they_were(
    client, library
):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "thread-1"})

    def refuse(operation):
        raise Refused(403, "AccessDeniedException")

    library.refuse = refuse
    with pytest.raises(ClientError):
        db.seed()
    assert db.version() == db.VERSION
    claim = store.found("claims", "Claim", claim_id="CLM-1001")
    assert claim["status"] == "in_progress"
