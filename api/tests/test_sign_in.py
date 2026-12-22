import json

import httpx
import pytest
from fastapi.testclient import TestClient

from api import agent_service, auth, store
from api.main import app
from api.tests.records import decide
from api.tests.tokens import (
    DANA,
    EMAILS,
    ISSUER,
    MARCUS,
    OTHER_KEY,
    POOL_ID,
    bearer,
    id_token,
    token,
)

LARGE = "CLM-1003"
NOT_SIGNED_IN = {
    "no token": {},
    "another key": bearer(token(key=OTHER_KEY)),
    "expired": bearer(token(expires_in=-60)),
    "another pool": bearer(
        token(changed={"iss": ISSUER.replace(POOL_ID, "eu-west-2_Another")})
    ),
    "another app client": bearer(token(changed={"client_id": "another-app-client"})),
    "another type": bearer(token(changed={"token_use": "refresh"})),
    "an ID token": bearer(id_token()),
    "an email the user wrote": bearer(
        token("someone@example.com", changed={"email": EMAILS["HND-01"]})
    ),
    "not a handler": bearer(token("someone@example.com")),
    "not a token": bearer("not-a-token"),
}
HANDLER_ACTIONS = {
    "sign_off_claim": ("/api/claims/CLM-1003/sign-off", None),
    "start_dispatch": ("/api/dispatches", {"concurrency": 3}),
    "start_evaluation": (
        "/api/evaluations",
        {"eval_set": "held_out", "tiny": True, "concurrency": 5},
    ),
}


@pytest.fixture
def service(monkeypatch):
    """Stand in for the agent, noting each request it gets."""
    received = []

    def handle(request):
        received.append(request)
        return httpx.Response(200, json={"accepted": True})

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(
        agent_service,
        "agent",
        lambda: httpx.Client(base_url=agent_service.AGENT_URL, transport=transport),
    )
    return received


def held_for_sign_off(client):
    client.post(f"/api/claims/{LARGE}/start", json={"thread_id": "thread-1"})
    decide(client, LARGE, "approve", 1500.0)


def everything(client):
    return (
        client.get("/api/claims").json(),
        client.get(f"/api/claims/{LARGE}").json(),
        client.get("/api/dispatches/latest", headers=DANA).json(),
        client.get("/api/evaluations", headers=DANA).json(),
    )


def test_get_me_gives_the_handler_signed_in(client):
    dana = client.get("/api/me", headers=DANA).json()
    assert dana == {
        "handler_id": "HND-01",
        "name": "Dana Whitfield",
        "role": "Senior Claims Handler",
        "can_approve_over_limit": True,
    }
    marcus = client.get("/api/me", headers=MARCUS).json()
    assert marcus["name"] == "Marcus Oyelaran"
    assert marcus["can_approve_over_limit"] is False


@pytest.mark.parametrize("headers", NOT_SIGNED_IN.values(), ids=NOT_SIGNED_IN)
def test_get_me_needs_a_handlers_token(anonymous, headers):
    response = anonymous.get("/api/me", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Sign in as a handler to do this."


def test_the_keys_are_the_pools_in_its_own_region(monkeypatch):
    path = f"{POOL_ID}/.well-known/jwks.json"
    amazon = "https://cognito-idp.eu-west-2.amazonaws.com"
    assert auth.keys_url() == f"{amazon}/{path}"
    monkeypatch.setenv("COGNITO_ENDPOINT", "http://127.0.0.1:8004/")
    assert auth.keys_url() == f"http://127.0.0.1:8004/{path}"


@pytest.mark.parametrize("action", HANDLER_ACTIONS)
@pytest.mark.parametrize("headers", NOT_SIGNED_IN.values(), ids=NOT_SIGNED_IN)
def test_a_handler_action_needs_a_handlers_token(
    client, service, agent_calls, action, headers
):
    held_for_sign_off(client)
    before = everything(client)
    path, body = HANDLER_ACTIONS[action]
    response = TestClient(app).post(path, json=body, headers=headers)
    assert response.status_code == 401
    assert everything(client) == before
    assert service == []
    assert agent_calls == []


def test_a_sign_off_takes_no_input_and_records_the_handler_signed_in(
    client, agent_calls
):
    held_for_sign_off(client)
    claim = client.post(f"/api/claims/{LARGE}/sign-off", headers=DANA).json()
    assert claim["signed_off_by"] == "HND-01"
    assert claim["signed_off_by_name"] == "Dana Whitfield"
    assert claim["signed_off_at"]
    assert agent_calls == [(LARGE, "decided")]


def test_a_handler_who_cant_sign_off_over_the_limit_is_told_who_can(
    client, agent_calls
):
    held_for_sign_off(client)
    response = client.post(f"/api/claims/{LARGE}/sign-off", headers=MARCUS)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You can't sign off payouts over $1,000.00. Dana Whitfield can."
    )
    assert client.get(f"/api/claims/{LARGE}").json()["status"] == "awaiting_sign_off"
    assert agent_calls == []


def test_a_signed_in_handler_starts_a_dispatch_and_an_evaluation(client, service):
    for path, body in list(HANDLER_ACTIONS.values())[1:]:
        started = client.post(path, json=body, headers=MARCUS)
        assert started.status_code == 202
        client.post(f"/api/runs/{started.json()['run_id']}/finish")
    asked = [json.loads(request.content)["operation"] for request in service]
    assert asked == ["work_run", "work_run"]


def test_the_seed_stores_each_handlers_email(client):
    emails = {h["handler_id"]: h["email"] for h in store.scan("handlers")}
    assert emails == {
        "HND-01": "dana.whitfield@undercover.com",
        "HND-02": "marcus.oyelaran@undercover.com",
        "HND-03": "priya.raman@undercover.com",
    }


def test_only_dana_can_sign_off_over_the_limit(client):
    handlers = client.get("/api/handlers", headers=DANA).json()
    able = [h["name"] for h in handlers if h["can_approve_over_limit"]]
    assert able == ["Dana Whitfield"]


def test_the_sign_off_has_no_body_and_handler_actions_need_a_token():
    spec = app.openapi()
    sign_off = spec["paths"]["/api/claims/{claim_id}/sign-off"]["post"]
    assert "requestBody" not in sign_off
    for path in ["/api/claims/{claim_id}/sign-off", "/api/dispatches", "/api/me"]:
        operation = next(iter(spec["paths"][path].values()))
        assert operation["security"] == [{"HTTPBearer": []}], path
