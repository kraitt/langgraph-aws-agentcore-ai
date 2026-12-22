"""The agent's own sign-in: which routes take it, and what it can't do."""

import re

import pytest
from fastapi.routing import APIRoute

from api.main import app
from api.tests.tokens import (
    AGENT,
    DANA,
    EMAILS,
    ISSUER,
    OTHER_KEY,
    POOL_ID,
    agent_token,
    bearer,
)

START = "/api/claims/CLM-1001/start"
THREAD = {"thread_id": "thread-1"}
ANOTHER_POOL = ISSUER.replace(POOL_ID, "eu-west-2_Another")
NOT_THE_AGENT = {
    "no token": {},
    "a handler": DANA,
    "expired": bearer(agent_token(expires_in=-60)),
    "another key": bearer(agent_token(key=OTHER_KEY)),
    "another pool": bearer(agent_token(changed={"iss": ANOTHER_POOL})),
    "another scope": bearer(agent_token(changed={"scope": "undercover/reader"})),
    "a longer scope": bearer(agent_token(changed={"scope": "undercover/agents"})),
    "another type": bearer(agent_token(changed={"token_use": "id"})),
    "a user with the scope": bearer(
        agent_token(changed={"username": EMAILS["HND-01"]})
    ),
    "another scheme": {"Authorization": f"Basic {agent_token()}"},
    "not a token": bearer("not-a-token"),
    "an empty token": {"Authorization": "Bearer"},
}
VALUES = {
    "approval_limit": 5000.0,
    "objectives": {"accuracy": 0.9, "grade": 2.0},
    "noise": {
        "accuracy": 0.04,
        "grade": 0.1,
        "cost_per_claim": 0.1,
        "seconds_per_claim": 0.2,
    },
    "tolerance": {
        "accuracy": 0.04,
        "grade": 0.1,
        "cost_per_claim": 0.1,
        "seconds_per_claim": 0.2,
    },
    "round_spending_limit": 0.5,
    "round_concurrency": 5,
}
HANDLER_ACTIONS = {
    "sign_off_claim": ("POST", "/api/claims/CLM-1003/sign-off", None),
    "send_back_claim": (
        "POST",
        "/api/claims/CLM-1003/send-back",
        {"note": "Look again."},
    ),
    "start_dispatch": ("POST", "/api/dispatches", {"concurrency": 3}),
    "cancel_dispatch": ("POST", "/api/dispatches/run-1/cancel", None),
    "start_evaluation": (
        "POST",
        "/api/evaluations",
        {"eval_set": "held_out", "tiny": True, "concurrency": 5},
    ),
    "stop_evaluation": ("POST", "/api/evaluations/eval-1/stop", None),
    "start_round": ("POST", "/api/rounds", None),
    "stop_round": ("POST", "/api/rounds/round-1/stop", None),
    "approve_proposal": ("POST", "/api/rounds/round-1/approval", None),
    "reject_proposal": ("POST", "/api/rounds/round-1/rejection", {"reason": "No."}),
    "change_settings": ("PUT", "/api/settings", VALUES),
    "choose_model": (
        "PUT",
        "/api/configuration/model",
        {"model": "deepseek.v3.2", "reasoning_effort": "default"},
    ),
    "choose_judge": (
        "PUT",
        "/api/settings/judge",
        {"model": "deepseek.v3.2", "reasoning_effort": "default"},
    ),
    "reset_claims": ("POST", "/api/reset", None),
    "reset_evaluations": ("POST", "/api/evaluations/reset", None),
    "reset_improvement": ("POST", "/api/improvement/reset", None),
}


def test_an_agent_route_works_with_the_agents_token(anonymous):
    response = anonymous.post(START, json=THREAD, headers=AGENT)
    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"


def test_the_agents_scope_may_be_one_of_many(anonymous):
    both = bearer(agent_token(changed={"scope": "undercover/reader undercover/agent"}))
    assert anonymous.post(START, json=THREAD, headers=both).status_code == 200


@pytest.mark.parametrize("headers", NOT_THE_AGENT.values(), ids=NOT_THE_AGENT)
def test_an_agent_route_refuses_anyone_else(anonymous, headers):
    response = anonymous.post(START, json=THREAD, headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Only the agent may do this."
    claim = anonymous.get("/api/claims/CLM-1001", headers=AGENT).json()
    assert claim["status"] == "waiting"


def test_a_shared_read_works_with_the_agents_token_or_a_handlers(anonymous):
    claim = "/api/claims/CLM-1001"
    assert anonymous.get(claim, headers=AGENT).status_code == 200
    assert anonymous.get(claim, headers=DANA).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [given for name, given in NOT_THE_AGENT.items() if name != "a handler"],
    ids=[name for name in NOT_THE_AGENT if name != "a handler"],
)
def test_a_shared_read_refuses_every_other_token(anonymous, headers):
    refused = anonymous.get("/api/claims/CLM-1001", headers=headers)
    assert refused.status_code == 401
    assert refused.json()["detail"] == "Sign in as a handler to do this."


def everything(client):
    """What a handler's action could change."""
    return [
        client.get(path, headers=DANA).json()
        for path in [
            "/api/claims",
            "/api/claims/CLM-1003",
            "/api/dispatches/latest",
            "/api/evaluations",
            "/api/rounds",
            "/api/settings",
            "/api/configuration/versions",
        ]
    ]


@pytest.mark.parametrize("action", HANDLER_ACTIONS)
def test_the_agent_never_stands_in_for_a_handler(anonymous, agent_calls, action):
    method, path, body = HANDLER_ACTIONS[action]
    before = everything(anonymous)
    response = anonymous.request(method, path, json=body, headers=AGENT)
    assert response.status_code == 401
    assert response.json()["detail"] == "Sign in as a handler to do this."
    assert everything(anonymous) == before
    assert agent_calls == []


def operations():
    """Every operation of the API, documented or not, with a path it answers."""
    return [
        pytest.param(method, re.sub(r"{.+?}", "1", route.path), id=route.operation_id)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/")
        for method in sorted(route.methods or ())
    ]


@pytest.mark.parametrize(("method", "path"), operations())
def test_every_route_but_the_health_check_needs_a_token(anonymous, method, path):
    response = anonymous.request(method, path)
    assert response.status_code == (200 if path == "/api/health" else 401)
