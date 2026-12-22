"""What the agent remembers of each customer, with AgentCore Memory stood in for."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from agents.claims_agent import api, claim_agent
from agents.claims_agent import memory as remembering
from agents.claims_agent.tests.stubs import approve, call, decide, screened, stub
from agents.claims_agent.tests.test_claim_agent import saved
from api import store
from api.tests import records
from api.tests.tokens import DANA

APPROVE_1001 = approve("CLM-1001", 420.0)
APPROVE_1003 = approve("CLM-1003", 1500.0)
GIRAFFE = "A giraffe ate Oliver's passport in Nairobi, and we declined the claim."
FACT = "Oliver travels to East Africa."


@pytest.fixture
def as_a_copy(client):
    """CLM-1001 made an evaluation's copy."""
    records.change_claim(
        "CLM-1001", copy_of="CLM-1002", evaluation_id="eval-1", queue=None
    )


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def search(query="earlier claims"):
    """Work CLM-1006 with one search of the memory, and say what the model is told."""
    model = stub(call("search_memory", query=query), decide("decline"))
    claim_agent.work_claim("CLM-1006", None, model)
    told = model.received[1][-1]
    assert isinstance(told, ToolMessage)
    return told


def test_a_decided_claim_saves_itself_and_its_decision(client, memory):
    claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    claim = get(client, "CLM-1001")
    [(told, its_claim), (said, its_decision)] = [
        (event["payload"][0]["conversational"]["role"], text)
        for event, text in zip(memory.events, memory.texts(), strict=True)
    ]
    assert (told, said) == ("USER", "ASSISTANT")
    for event in memory.events:
        assert (event["memoryId"], event["actorId"], event["sessionId"]) == (
            "memory-1",
            claim["customer_id"],
            "CLM-1001",
        )
    for part in ["summary", "claim_type", "incident_date", "incident_location"]:
        assert claim[part] in its_claim
    for item in claim["items"]:
        assert item["description"] in its_claim
    for part in ["approve", "$420.00", claim["section"], claim["reason"]]:
        assert part in its_decision


def test_the_story_and_the_documents_stay_on_the_claim(client, memory):
    claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    claim = get(client, "CLM-1001")
    saved = " ".join(memory.texts())
    assert claim["story"] not in saved
    assert claim["documents"]
    for document in claim["documents"]:
        assert document["content"] not in saved


def test_a_claim_that_stops_after_its_decision_is_saved_once(
    client, memory, monkeypatch
):
    request, stopped = api.request, []

    def stop_first(method, path, body=None):
        if path.endswith("/payment") and not stopped:
            stopped.append(True)
            raise KeyboardInterrupt
        return request(method, path, body)

    monkeypatch.setattr(api, "request", stop_first)
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    claim_agent.work_claim("CLM-1001", None, stub())
    assert get(client, "CLM-1001")["paid_amount"] == 420.0
    assert len(memory.events) == 2


def test_a_claim_that_stops_after_its_payment_is_still_saved_once(
    client, memory, monkeypatch
):
    save, stopped = remembering.save, []

    def stop_first(store, claim):
        if not stopped:
            stopped.append(claim["paid_amount"])
            raise KeyboardInterrupt
        return save(store, claim)

    monkeypatch.setattr(remembering, "save", stop_first)
    with pytest.raises(KeyboardInterrupt):
        claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    assert (stopped, memory.events) == ([420.0], [])

    for _ in range(2):
        claim_agent.work_claim("CLM-1001", None, stub())
    assert len(memory.events) == 2
    found = client.get("/api/claims/CLM-1001/steps", headers=DANA).json()
    names = [(step["kind"], step["name"]) for step in found]
    assert names.count(("tool_call", "pay_claim")) == 1
    assert names[-2:] == [("tool_result", "pay_claim"), ("memory_save", "memory")]


def test_a_claim_that_waits_for_a_sign_off_is_saved_after_it(client, memory):
    claim_agent.work_claim("CLM-1003", None, stub(APPROVE_1003))
    claim = get(client, "CLM-1003")
    assert (claim["status"], len(saved(claim).interrupts)) == ("awaiting_sign_off", 1)
    assert memory.events == []
    client.post("/api/claims/CLM-1003/sign-off", headers=DANA)
    claim_agent.work_claim("CLM-1003", None, stub())
    assert len(memory.events) == 2


def test_nothing_is_saved_for_a_claim_the_check_refers(client, memory):
    checker = stub(screened(True, "The story gives instructions."))
    claim_agent.work_claim("CLM-1001", None, stub(), checker)
    assert get(client, "CLM-1001")["decision"] == "refer"
    assert memory.events == []


@pytest.mark.usefixtures("as_a_copy")
def test_an_evaluations_copy_has_no_memory(client, memory):
    model = stub(APPROVE_1001)
    claim_agent.work_claim("CLM-1001", None, model)
    assert get(client, "CLM-1001")["decision"] == "approve"
    assert memory.events == []
    assert "search_memory" not in model.bound[0]["tools"]


def test_nothing_is_saved_without_a_decision(client, memory):
    claim_agent.work_claim("CLM-1001", None, stub(call("get_claim"), AIMessage("Hm.")))
    assert memory.events == []


def test_a_search_finds_only_the_customers_earlier_claims(client, memory):
    memory.records = {
        "/customers/CUS-3005/facts/": FACT,
        "/customers/CUS-3005/claims/CLM-1005/": GIRAFFE,
        "/customers/CUS-3005/claims/CLM-1006/": "The claim being worked.",
        "/customers/CUS-3001/facts/": "Another customer's.",
    }
    told = search("broken things")
    assert (told.status, json.loads(told.text)) == ("success", [FACT, GIRAFFE])
    [asked] = memory.searches
    assert asked["namespacePath"] == "/customers/CUS-3005"
    assert asked["searchCriteria"]["searchQuery"] == "broken things"


def test_with_no_memory_the_model_has_no_tool_for_it(client):
    model = stub(APPROVE_1001)
    claim_agent.work_claim("CLM-1001", None, model)
    assert "search_memory" not in model.bound[0]["tools"]


def test_a_save_that_fails_leaves_the_claim_its_decision(client, memory, caplog):
    memory.down = True
    claim_agent.work_claim("CLM-1001", None, stub(APPROVE_1001))
    claim = get(client, "CLM-1001")
    assert (claim["decision"], claim["paid_amount"]) == ("approve", 420.0)
    [warning] = [r for r in caplog.records if r.name == "agents.claims_agent.memory"]
    assert warning.levelname == "WARNING"
    assert "CLM-1001" in warning.getMessage()


def test_a_search_that_fails_is_a_refusal(client, memory):
    memory.down = True
    told = search()
    assert told.status == "error"
    assert told.text.startswith("Error: refused by memory: ")
    [content] = [s["content"] for s in store.scan("steps") if s["kind"] == "refusal"]
    assert json.loads(content)["by"] == "memory"
