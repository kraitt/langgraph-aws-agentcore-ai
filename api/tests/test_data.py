"""The Data page's routes: every table, a page at a time, as it's stored, read-only, to
any signed-in handler and never to the agent."""

import base64
import json

import pytest
from fastapi.routing import APIRoute

from api import data, store, tables
from api.tests.tokens import AGENT, DANA, MARCUS, signed_in

UNREADABLE = "That page marker can't be read. Start again from the first page."


def read_all(client, table):
    """Every page of a table, following each page's marker to the end."""
    pages = [client.get(f"/api/data/{table}", params={"after": ""}, headers=DANA)]
    while pages[-1].json()["next"]:
        after = pages[-1].json()["next"]
        pages.append(
            client.get(f"/api/data/{table}", params={"after": after}, headers=DANA)
        )
    assert all(page.status_code == 200 for page in pages)
    return [page.json() for page in pages]


def items(pages):
    return [item for page in pages for item in page["items"]]


def marker(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode()


def test_every_table_is_listed_with_its_keys(client):
    response = client.get("/api/data", headers=DANA)
    assert response.status_code == 200
    listed = response.json()
    assert [table["name"] for table in listed] == [t.name for t in tables.TABLES]
    assert {
        "name": "steps",
        "table_name": "undercover_steps",
        "keys": ["claim_id", "step_id"],
    } in listed


@pytest.mark.parametrize("path", ["/api/data", "/api/data/claims?after="])
@pytest.mark.parametrize(
    ("headers", "code"),
    [
        (DANA, 200),
        (MARCUS, 200),
        (signed_in("HND-03"), 200),
        (AGENT, 401),
        ({}, 401),
    ],
    ids=["Dana", "Marcus", "Priya", "the agent", "no token"],
)
def test_any_handler_reads_the_data_and_the_agent_never_does(
    client, anonymous, path, headers, code
):
    response = anonymous.get(path, headers=headers)
    assert response.status_code == code
    if headers is AGENT:
        assert response.json()["detail"] == "Sign in as a handler to do this."


def test_a_table_reads_to_its_end_a_page_at_a_time(client):
    pages = read_all(client, "claims")
    assert len(pages[0]["items"]) == store.PAGE
    assert pages[0]["next"]
    assert pages[-1]["next"] is None
    read = [item["claim_id"] for item in items(pages)]
    assert len(read) == len(set(read))
    assert set(read) == {item["claim_id"] for item in store.scan("claims")}


def test_a_number_key_pages_on(client):
    store.put_all(
        "steps",
        [{"claim_id": "CLM-1001", "step_id": n, "kind": "message"} for n in range(30)],
    )
    read = [item["step_id"] for item in items(read_all(client, "steps"))]
    assert sorted(read) == list(range(30))
    assert all(isinstance(step_id, int) for step_id in read)


def test_an_item_comes_back_as_it_is_stored(client):
    customer = next(
        item
        for item in items(read_all(client, "customers"))
        if item["customer_id"] == "CUS-3001"
    )
    assert customer["data"]["email"] == "maya.patel@example.com"
    assert customer["data"]["address"]["city"] == "Jersey City"


def test_binary_comes_back_as_base64_and_a_set_as_a_list(client):
    store.put(
        "checkpoints",
        {"PK": "t", "SK": "c", "payload": b"\x00\x01zip", "tags": {"b", "a"}},
    )
    [item] = items(read_all(client, "checkpoints"))
    assert item["payload"] == base64.b64encode(b"\x00\x01zip").decode()
    assert item["tags"] == ["a", "b"]


def test_an_unknown_table_is_a_404(client):
    response = client.get("/api/data/nothing?after=", headers=DANA)
    assert response.status_code == 404
    assert response.json()["detail"] == "Table nothing not found"


@pytest.mark.parametrize(
    "after",
    [
        "not base64!",
        base64.urlsafe_b64encode(b"not json").decode(),
        marker([1]),
        marker({"wrong": "x"}),
        marker({"claim_id": 5}),
    ],
    ids=["not base64", "not json", "not an object", "not the table's key", "a number"],
)
def test_a_page_marker_that_cant_be_read_is_a_400(client, after):
    response = client.get("/api/data/claims", params={"after": after}, headers=DANA)
    assert response.status_code == 400
    assert response.json()["detail"] == UNREADABLE


def test_the_data_routes_only_read():
    """FastAPI lists an included router in app.routes as one entry, so this reads the
    router's own."""
    routes = [route for route in data.router.routes if isinstance(route, APIRoute)]
    assert [route.path for route in routes] == ["/api/data", "/api/data/{table}"]
    assert all(route.methods == {"GET"} for route in routes)


@pytest.mark.parametrize(
    ("table", "key"),
    [
        ("claims", {"claim_id": ""}),
        ("claims", {"claim_id": "x" * 1025}),
        ("steps", {"claim_id": "CLM-1001", "step_id": 10**40}),
    ],
    ids=["empty text", "text too long", "a number too big"],
)
def test_a_marker_dynamodb_would_refuse_is_a_400(client, table, key):
    response = client.get(
        f"/api/data/{table}", params={"after": marker(key)}, headers=DANA
    )
    assert response.status_code == 400
    assert response.json()["detail"] == UNREADABLE
