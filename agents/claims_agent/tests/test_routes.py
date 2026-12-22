"""The two routes to the claim agent's tools: the Gateway, and the app itself."""

import asyncio
import inspect
import json

import pytest
from langchain_core.messages import ToolMessage

from agents.claims_agent import (
    api,
    claim_agent,
    direct,
    gateway,
    harness,
    identity,
    mcp_client,
    tools,
)
from agents.claims_agent.tests.stand_in import DENIED, UNREACHABLE, URL, Gateway
from agents.claims_agent.tests.stubs import approve, call, decide, screened, stub
from agents.claims_agent.tests.test_claim_agent import saved
from api.tests.tokens import AGENTS_TOKEN, DANA, agent_token
from context.server import TOOLS

REAL_CLIENT = mcp_client.client  # The conftest stands in for it.
ROUTES: list[tools.Route] = [direct, gateway]
LINE = {"description": "Hotel", "amount": 420.0, "kind": "expense"}
CALCULATE = call("calculate_payout", benefit="trip_delay", lines=[LINE])
WORK = [
    call("get_claim"),
    call("get_policy"),
    call("get_claim_history"),
    CALCULATE,
    decide("approve", 420.0),
]


@pytest.fixture
def through_gateway(client, monkeypatch):
    """The stand-in Gateway, in use from here on."""
    stand_in = Gateway(client)
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    monkeypatch.setattr(mcp_client, "client", stand_in.client)
    return stand_in


@pytest.fixture(params=["direct", "gateway"])
def each_route(request, client):
    """The client, on each route in turn."""
    if request.param == "gateway":
        request.getfixturevalue("through_gateway")
    return client


@pytest.fixture
def higher_limit(client):
    """The approval limit raised to $5,000, above the Gateway's Policy."""
    settings = client.get("/api/settings", headers=DANA).json()
    settings.pop("changes")
    body = {**settings, "approval_limit": 5000.0}
    client.put("/api/settings", json=body, headers=DANA)


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def steps(client, claim_id):
    found = client.get(f"/api/claims/{claim_id}/steps", headers=DANA).json()
    return [(step["kind"], step["name"], step["content"]) for step in found]


def refusals(client, claim_id):
    return [
        json.loads(c) for kind, _, c in steps(client, claim_id) if kind == "refusal"
    ]


def test_the_models_tools_and_the_payment_go_through_the_gateway(
    through_gateway, client
):
    claim_agent.work_claim("CLM-1001", None, stub(*WORK))
    assert get(client, "CLM-1001")["paid_amount"] == 420.0
    names = [name for name, _ in through_gateway.calls]
    for operation in [
        "get_claim",
        "get_policy",
        "get_claim_history",
        "calculate_payout",
        "record_decision",
    ]:
        assert f"undercover-app___{operation}" in names
    assert names[-1] == "undercover-app___pay_claim"
    assert through_gateway.calls[-1][1] == {"claim_id": "CLM-1001", "amount": 420.0}


def test_every_request_to_the_gateway_carries_the_agents_token(through_gateway):
    claim_agent.work_claim("CLM-1001", None, stub(*WORK))
    sent = [headers["authorization"] for headers in through_gateway.headers]
    assert set(sent) == {f"Bearer {AGENTS_TOKEN}"}


def test_a_token_renewed_partway_through_a_claim_is_the_one_sent(
    through_gateway, client, monkeypatch
):
    renewed, answer = agent_token(expires_in=7200), through_gateway.answer

    def renew():
        identity.kept.token, identity.kept.ends = renewed, float("inf")

    def ending_after_the_policy(method, params):
        answered = answer(method, params)
        if params.get("name") == "undercover-app___get_policy":
            identity.kept.ends = 0.0
        return answered

    monkeypatch.setattr(identity, "renew", renew)
    monkeypatch.setattr(through_gateway, "answer", ending_after_the_policy)
    claim_agent.work_claim("CLM-1001", None, stub(*WORK))
    assert get(client, "CLM-1001")["paid_amount"] == 420.0
    sent = [headers["authorization"] for headers in through_gateway.headers]
    turned = sent.index(f"Bearer {renewed}")
    assert set(sent[:turned]) == {f"Bearer {AGENTS_TOKEN}"}
    assert set(sent[turned:]) == {f"Bearer {renewed}"}


def test_the_bookkeeping_goes_straight_to_the_app(through_gateway, monkeypatch):
    paths, request = [], api.request

    def watched(method, path, body=None):
        paths.append(f"{method} {path}")
        return request(method, path, body)

    monkeypatch.setattr(api, "request", watched)
    claim_agent.work_claim("CLM-1001", None, stub(*WORK))
    assert "POST /api/claims/CLM-1001/steps" in paths
    assert "POST /api/claims/CLM-1001/start" in paths
    assert "POST /api/claims/CLM-1001/payment" not in paths
    assert "POST /api/claims/CLM-1001/decision" not in paths
    names = {name for name, _ in through_gateway.calls}
    assert all("___" in name for name in names)


def test_both_routes_give_the_model_the_same_tools(client):
    claim = api.get_claim("CLM-1001")
    given = [
        [
            (t.name, t.description, t.get_input_jsonschema())
            for t in tools.claim_tools(claim, route, "The maker")
        ]
        for route in ROUTES
    ]
    assert given[0] == given[1]
    for _, _, schema in given[0]:
        assert not {"claim_id", "policy_id", "customer_id"} & set(
            schema.get("properties", {})
        )


def test_get_claim_gives_the_check_and_the_model_the_same_text(each_route):
    model, checker = stub(*WORK), stub(screened(False))
    claim_agent.work_claim("CLM-1001", None, model, checker)
    [[_, read]] = checker.received
    result = model.received[1][-1]
    assert result.name == "get_claim"
    assert result.text == read.text == tools.claim_text(json.loads(read.text))


def test_the_text_of_a_claim_is_the_same_on_both_routes(client, monkeypatch):
    texts = []
    for route in ROUTES:
        if route is gateway:
            monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
            monkeypatch.setattr(mcp_client, "client", Gateway(client).client)
        claim = api.get_claim("CLM-1001")
        first = tools.claim_tools(claim, route, "The maker")[0]
        assert first.name == "get_claim"
        texts.append(first.invoke({}))
    assert texts[0] == texts[1]


def test_a_refusal_by_the_app_reaches_the_model_and_the_work_goes_on(each_route):
    model = stub(approve("CLM-1001", 500.0), approve("CLM-1001", 420.0))
    claim_agent.work_claim("CLM-1001", None, model)
    assert get(each_route, "CLM-1001")["payout"] == 420.0
    told = model.received[1][-1]
    assert isinstance(told, ToolMessage)
    assert told.status == "error"
    reason = "An approval can't pay more than the amount claimed, $420.00"
    assert told.text == f"Error: refused by the app: {reason}"
    assert refusals(each_route, "CLM-1001") == [{"by": "the app", "reason": reason}]


def test_a_tool_the_gateway_refuses_is_recorded_as_its_refusal(through_gateway, client):
    through_gateway.denied.add("undercover-app___get_policy")
    model = stub(call("get_policy"), approve("CLM-1001", 420.0))
    claim_agent.work_claim("CLM-1001", None, model)
    assert get(client, "CLM-1001")["status"] == "decided"
    assert refusals(client, "CLM-1001") == [{"by": "the Gateway", "reason": DENIED}]
    told = model.received[1][-1]
    assert isinstance(told, ToolMessage)
    assert (told.status, told.text) == (
        "error",
        f"Error: refused by the Gateway: {DENIED}",
    )


@pytest.mark.usefixtures("higher_limit")
def test_a_payment_the_gateway_refuses_waits_for_a_sign_off(
    through_gateway, client, memory
):
    through_gateway.denied.add("undercover-app___pay_claim")
    line = claim_agent.work_claim("CLM-1003", None, stub(approve("CLM-1003", 1500.0)))
    assert "waiting for sign-off" in line
    held = get(client, "CLM-1003")
    assert (held["status"], held["paid_amount"]) == ("awaiting_sign_off", None)
    assert held["payment_refused"] == DENIED
    assert refusals(client, "CLM-1003") == [{"by": "the Gateway", "reason": DENIED}]
    assert (len(saved(held).interrupts), memory.events) == (1, [])

    signed = client.post("/api/claims/CLM-1003/sign-off", headers=DANA).json()
    assert (signed["status"], signed["paid_amount"]) == ("decided", 1500.0)
    claim_agent.work_claim("CLM-1003", None, stub())
    after = get(client, "CLM-1003")
    assert after["paid_at"] == signed["paid_at"]
    assert (saved(after).next, len(memory.events)) == ((), 2)
    names = [name for name, _ in through_gateway.calls]
    assert names.count("undercover-app___pay_claim") == 1


LOOKUPS = {
    "lookup_term": ({"term": "unattended"}, "Out of your sight"),
    "describe_fields": ({"record": "policy"}, "The plan bought."),
    "get_plan": ({"plan": "premium"}, "UnderCover Premium"),
    "get_claim_rules": ({}, "Filing window"),
    "search_reference_data": ({"query": "lisbon strike"}, "air traffic"),
    "search_documents": ({"query": "unattended"}, "Baggage and Personal Effects"),
    "read_section": ({"document": "claims_manual", "number": 14}, "## 14. Records"),
}


@pytest.mark.parametrize("tool", LOOKUPS)
def test_each_of_the_context_layers_tools_answers(each_route, tool):
    inputs, expected = LOOKUPS[tool]
    model = stub(call(tool, **inputs), approve("CLM-1001", 420.0))
    claim_agent.work_claim("CLM-1001", None, model)
    told = model.received[1][-1]
    assert isinstance(told, ToolMessage)
    assert (told.name, told.status) == (tool, "success")
    assert expected in told.text
    assert json.loads(told.text)["sources"]
    assert get(each_route, "CLM-1001")["status"] == "decided"


def test_a_refusal_by_the_context_layer_reaches_the_model(each_route):
    missing = call("read_section", document="claims_manual", number=99)
    model = stub(missing, approve("CLM-1001", 420.0))
    claim_agent.work_claim("CLM-1001", None, model)
    told = model.received[1][-1]
    assert isinstance(told, ToolMessage)
    assert told.status == "error"
    assert told.text.startswith("Error: refused by the context layer: ")
    assert "There's no section 99 in claims_manual" in told.text
    [refusal] = refusals(each_route, "CLM-1001")
    assert refusal["by"] == "the context layer"


def test_the_context_layers_tools_are_the_claim_agents(client):
    claim = api.get_claim("CLM-1001")
    named = {t.name: t for t in tools.claim_tools(claim, direct, "The maker")}
    for served in TOOLS:
        tool = named[served.__name__]
        expected = list(inspect.signature(served).parameters)
        assert list(tool.get_input_jsonschema().get("properties", {})) == expected


def test_a_gateway_out_of_reach_is_an_error_and_no_refusal(client, monkeypatch):
    monkeypatch.setattr(mcp_client, "client", REAL_CLIENT)
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", UNREACHABLE)
    with pytest.raises(Exception, match="connection attempts failed") as raised:
        gateway.app("get_claim", {"claim_id": "CLM-1001"})
    assert not isinstance(raised.value, (harness.Refused, ExceptionGroup))


def test_the_route_is_chosen_when_a_claims_graph_is_built(monkeypatch):
    assert tools.route() is direct
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", URL)
    assert tools.route() is gateway


@pytest.mark.usefixtures("through_gateway")
def test_a_call_leaves_the_main_threads_event_loop_alone():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    gateway.app("get_claim", {"claim_id": "CLM-1001"})
    assert asyncio.get_event_loop() is loop
    assert not loop.is_closed()


def test_the_app_is_wherever_undercover_api_says(monkeypatch):
    assert str(api.backend().base_url) == "http://localhost:8000"
    monkeypatch.setenv("UNDERCOVER_API", "https://app.example.com")
    assert str(api.backend().base_url) == "https://app.example.com"


def test_a_payout_over_the_limit_waits_with_no_refusal(client):
    claim_agent.work_claim("CLM-1003", None, stub(approve("CLM-1003", 1500.0)))
    assert get(client, "CLM-1003")["payment_refused"] is None
