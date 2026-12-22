"""The steps a claim's work leaves for its page, on each route to the tools."""

import json

import pytest

from agents.claims_agent import claim_agent, mcp_client
from agents.claims_agent.tests.stand_in import URL, Gateway
from agents.claims_agent.tests.stubs import approve, call, decide, stub
from api.tests.tokens import DANA


def steps(client, claim_id="CLM-1001"):
    found = client.get(f"/api/claims/{claim_id}/steps", headers=DANA).json()
    return [(step["kind"], step["name"], step["content"]) for step in found]


def test_a_lookup_holds_what_was_asked_and_where_the_answer_came_from(client):
    model = stub(call("lookup_term", term="unattended"), approve("CLM-1001", 420.0))
    claim_agent.work_claim("CLM-1001", None, model)
    [(name, content)] = [(n, c) for k, n, c in steps(client) if k == "lookup"]
    found = json.loads(content)
    assert name == "lookup_term"
    assert (found["tool"], found["asked"]) == ("lookup_term", {"term": "unattended"})
    assert found["answer"]["term"] == "Unattended"
    assert found["answer"]["sources"] == [
        {
            "file": "glossary.yaml",
            "system": "The policy wording, version 2026.1",
            "owner": "Legal",
            "reviewed": "2026-09-01",
        }
    ]
    assert json.loads(model.received[1][-1].text) == found["answer"]


@pytest.mark.parametrize("on_gateway", [False, True], ids=["direct", "gateway"])
def test_each_step_is_named_as_its_route_names_the_tool(
    client, memory, monkeypatch, on_gateway
):
    app = context = ""
    if on_gateway:
        app, context = "undercover-app___", "undercover-context___"
        monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
        monkeypatch.setattr(mcp_client, "client", Gateway(client).client)
    memory.records = {"/customers/CUS-3001/facts/": "They travel to Rome."}
    model = stub(
        call("get_claim"),
        call("lookup_term", term="carrier"),
        call("search_memory", query="Rome"),
        decide("approve", 420.0),
        approve("CLM-1001", 420.0),
    )
    claim_agent.work_claim("CLM-1001", None, model)

    found = steps(client)
    assert [(kind, name) for kind, name, _ in found] == [
        ("message", "security_check"),
        ("tool_call", f"{app}get_claim"),
        ("tool_result", f"{app}get_claim"),
        ("tool_call", f"{context}lookup_term"),
        ("lookup", f"{context}lookup_term"),
        ("tool_call", "search_memory"),
        ("memory_search", "search_memory"),
        ("tool_call", f"{app}record_decision"),
        ("refusal", f"{app}record_decision"),
        ("tool_call", f"{app}calculate_payout"),
        ("tool_call", f"{app}record_decision"),
        ("tool_result", f"{app}calculate_payout"),
        ("tool_result", f"{app}record_decision"),
        ("tool_call", f"{app}pay_claim"),
        ("tool_result", f"{app}pay_claim"),
        ("memory_save", "memory"),
    ]
    contents = {kind: content for kind, _, content in found}
    assert json.loads(contents["memory_search"]) == {
        "query": "Rome",
        "found": ["They travel to Rome."],
    }
    assert json.loads(contents["memory_save"]) == dict(
        zip(["claim", "decision"], memory.texts(), strict=True)
    )


def test_a_save_that_fails_leaves_no_step(client, memory):
    memory.down = True
    claim_agent.work_claim("CLM-1001", None, stub(approve("CLM-1001", 420.0)))
    assert "memory_save" not in [kind for kind, _, _ in steps(client)]
