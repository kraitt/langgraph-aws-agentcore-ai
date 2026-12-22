"""The agent's own API document, which the Gateway makes its tools from."""

import pytest

from api.tests.tokens import AGENT, DANA

DOCUMENT = "/api/agent/openapi.json"
OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


@pytest.fixture
def document(client):
    return client.get(DOCUMENT).json()


@pytest.fixture
def operations(document):
    return {
        operation["operationId"]: operation
        for methods in document["paths"].values()
        for operation in methods.values()
    }


def test_the_document_has_exactly_the_agents_operations(document, operations):
    assert set(operations) == OPERATIONS
    assert "servers" not in document


def test_each_operation_has_a_one_line_description_and_no_key_among_its_inputs(
    document, operations
):
    for operation in operations.values():
        assert operation["description"]
        assert "\n" not in operation["description"]
        assert "security" not in operation
        inputs = {given["name"].lower() for given in operation.get("parameters", [])}
        assert not inputs & {"x-api-key", "authorization"}
        assert all(given["required"] for given in operation.get("parameters", []))
    assert "securitySchemes" not in document["components"]


def test_the_payments_input_is_the_amount(document, operations):
    body = operations["pay_claim"]["requestBody"]["content"]["application/json"]
    name = body["schema"]["$ref"].rsplit("/", 1)[-1]
    assert list(document["components"]["schemas"][name]["properties"]) == ["amount"]


def test_the_document_needs_the_agents_token_or_a_handlers(anonymous):
    assert anonymous.get(DOCUMENT).status_code == 401
    assert anonymous.get(DOCUMENT, headers=AGENT).status_code == 200
    assert anonymous.get(DOCUMENT, headers=DANA).status_code == 200


@pytest.mark.parametrize(
    "path", ["/api/documents/search?query=a", "/api/documents/claims_manual/sections/9"]
)
def test_the_documents_are_read_in_the_context_layer_instead(client, path):
    assert client.get(path).status_code == 404
