"""The context layer's tools, against the real files."""

import asyncio
import base64
import json
from typing import Any, cast

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from context import files, server

TOOLS = {
    "lookup_term",
    "describe_fields",
    "get_plan",
    "get_claim_rules",
    "search_reference_data",
    "search_documents",
    "read_section",
}
HOST = "abc.lambda-url.eu-west-2.on.aws"


def ask(tool, **inputs):
    """Call a tool on the server and read its answer."""
    [content] = cast(Any, run(server.build_server().call_tool(tool, inputs)))
    return json.loads(content.text)


def run(work):
    """asyncio.run would leave the main thread with no loop, which Mangum asks for."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(work)
    finally:
        loop.close()


def sources(answer):
    return [source["file"] for source in answer["sources"]]


@pytest.mark.parametrize("term", ["Unattended", "UNATTENDED", " unattended "])
def test_a_term_gives_its_definition_and_section_whatever_its_case(term):
    answer = ask("lookup_term", term=term)
    assert answer["term"] == "Unattended"
    assert answer["definition"].startswith("Out of your sight and out of your reach")
    assert answer["sections"] == [5]
    assert answer["sources"] == [
        {
            "file": "glossary.yaml",
            "system": "The policy wording, version 2026.1",
            "owner": "Legal",
            "reviewed": "2026-09-01",
        }
    ]


def test_an_unknown_term_gives_the_terms_there_are():
    answer = ask("lookup_term", term="zeppelin")
    assert len(answer["terms"]) == 13
    assert "Unattended" in answer["terms"]
    assert sources(answer) == ["glossary.yaml"]


@pytest.mark.parametrize(
    ("record", "field"),
    [("claim", "story"), ("policy", "add_ons"), ("previous_claim", "filed_on")],
)
def test_the_fields_of_each_record_are_described(record, field):
    answer = ask("describe_fields", record=record)
    assert field in {each["field"] for each in answer["fields"]}
    assert sources(answer) == ["data_dictionary.yaml"]


def test_a_plan_gives_its_figures_and_the_add_ons():
    answer = ask("get_plan", plan="premium")
    assert (answer["deductible"], answer["per_item_limit"]) == (50.0, 300.0)
    assert answer["deductible_applies_to"] == ["baggage", "emergency_medical"]
    assert {add_on["add_on"] for add_on in answer["add_ons"]} == {
        "adventure_sports",
        "pre_existing_waiver",
        "electronics_plus",
    }
    assert sources(answer) == ["plans.yaml"]


@pytest.mark.parametrize(
    ("plan", "deductible", "per_item_limit"),
    [("economy", 100.0, 150.0), ("first", 0.0, 500.0)],
)
def test_each_plan_gives_its_own_figures(plan, deductible, per_item_limit):
    answer = ask("get_plan", plan=plan)
    assert answer["plan"] == plan
    assert answer["deductible"] == deductible
    assert answer["per_item_limit"] == per_item_limit


def test_the_claim_rules():
    answer = ask("get_claim_rules")
    assert len(answer["rules"]) == 4
    assert sources(answer) == ["claim_rules.yaml"]


def test_the_reference_data_is_searched_for_every_word_whatever_the_case():
    answer = ask("search_reference_data", query="LISBON strike")
    [fact] = answer["facts"]
    assert fact["topic"] == "events"
    assert "air traffic controllers" in fact["fact"]
    assert sources(answer) == ["reference_data.yaml"]
    assert ask("search_reference_data", query="lisbon zeppelin")["facts"] == []


def test_a_search_of_the_documents_names_the_file_of_each_section():
    answer = ask("search_documents", query="UNATTENDED")
    found = {(s["document"], s["number"], s["file"]) for s in answer["sections"]}
    assert ("policy_wording", 5, "policy_wording.md") in found
    assert ("claims_manual", 7, "claims_manual.md") in found
    assert all("text" not in section for section in answer["sections"])
    assert sources(answer) == ["policy_wording.md", "claims_manual.md"]
    assert sources(ask("search_documents", query="jury subpoena")) == [
        "policy_wording.md"
    ]


def test_a_search_that_finds_nothing_names_the_files_it_searched():
    answer = ask("search_documents", query="zeppelin")
    assert answer["sections"] == []
    assert sources(answer) == ["policy_wording.md", "claims_manual.md"]


def test_a_section_is_read_in_full():
    answer = ask("read_section", document="claims_manual", number=14)
    assert (answer["title"], answer["number"]) == ("Records", 14)
    assert answer["text"].startswith("## 14. Records")
    assert "treated as not yet made" in answer["text"]
    assert sources(answer) == ["claims_manual.md"]


def test_section_0_is_the_text_before_the_first_section():
    answer = ask("read_section", document="policy_wording", number=0)
    assert answer["title"] == "About this document"
    assert answer["text"].startswith("# UnderCover Travel Insurance: Policy Wording")
    assert "## 1." not in answer["text"]


@pytest.mark.parametrize("number", [99, -1])
def test_a_section_that_doesnt_exist_is_an_error(number):
    with pytest.raises(ToolError, match=f"no section {number}"):
        ask("read_section", document="claims_manual", number=number)


@pytest.mark.parametrize(
    ("tool", "inputs"),
    [
        ("get_plan", {"plan": "platinum"}),
        ("describe_fields", {"record": "handler"}),
        ("read_section", {"document": "handbook", "number": 1}),
    ],
)
def test_an_unknown_choice_is_an_error(tool, inputs):
    with pytest.raises(ToolError):
        ask(tool, **inputs)


def test_every_source_is_named_in_full_and_no_section_holds_front_matter():
    assert len(files.SOURCES) == 7
    for source in files.SOURCES.values():
        assert all(source[part] for part in ["file", "system", "owner", "reviewed"])
    assert [s["number"] for s in files.SECTIONS if s["document"] == "policy_wording"]
    for section in files.SECTIONS:
        assert "reviewed:" not in section["text"]
        assert not section["text"].startswith("---")


def test_the_tools_only_read_and_their_inputs_are_all_required():
    tools = run(server.build_server().list_tools())
    assert {tool.name for tool in tools} == TOOLS
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.readOnlyHint
        assert tool.description
        assert "\n" not in tool.description
        properties = tool.inputSchema.get("properties", {})
        assert set(tool.inputSchema.get("required", [])) == set(properties)
        assert tool.outputSchema is None


def post(method, params):
    """Post one MCP message to the Lambda handler, as a Function URL does."""
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/mcp",
        "rawQueryString": "",
        "headers": {
            "host": HOST,
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        },
        "requestContext": {
            "domainName": HOST,
            "http": {
                "method": "POST",
                "path": "/mcp",
                "protocol": "HTTP/1.1",
                "sourceIp": "203.0.113.7",
                "userAgent": "test",
            },
            "stage": "$default",
        },
        "body": json.dumps(message),
        "isBase64Encoded": False,
    }
    reply = server.handler(event, cast(Any, None))
    body = reply["body"]
    if reply["isBase64Encoded"]:
        body = base64.b64decode(body).decode()
    assert reply["statusCode"] == 200, body
    return json.loads(body)["result"]


def test_the_lambda_handler_answers_one_request_after_another():
    listed = post("tools/list", {})
    assert {tool["name"] for tool in listed["tools"]} == TOOLS
    called = post(
        "tools/call", {"name": "lookup_term", "arguments": {"term": "carrier"}}
    )
    assert not called["isError"]
    [content] = called["content"]
    assert json.loads(content["text"])["term"] == "Carrier"


def test_the_lambda_handler_reports_a_tools_error_in_its_result():
    called = post(
        "tools/call",
        {
            "name": "read_section",
            "arguments": {"document": "claims_manual", "number": 99},
        },
    )
    assert called["isError"]
    assert "no section 99" in called["content"][0]["text"]
