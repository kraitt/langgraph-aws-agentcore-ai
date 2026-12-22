"""The Copilot's client to our app. Every request carries the handler's sign-in, and
there's no way here to send the agent's key, so the Copilot can see and do only what
the handler can. Its connection to the app is its own too.

None of these reads holds our handlers' decisions on the labeled sets.
"""

import json
import os
from typing import Any

import httpx

from agents.copilot_agent.harness import Refused

APP = "the app"
BACKEND_URL = "http://localhost:8000"  # Or UNDERCOVER_API's address.
BACKEND_TIMEOUT = 30


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    url = os.getenv("UNDERCOVER_API", BACKEND_URL)
    return httpx.Client(base_url=url, timeout=BACKEND_TIMEOUT)


def request(
    sign_in: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {sign_in}"}
    with backend() as client:
        return client.request(method, path, json=body, params=params, headers=headers)


def call(
    sign_in: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> Any:
    """Call the app as the handler and return its reply. A request the app refuses
    raises Refused with its reason, and any other error raises."""
    response = request(sign_in, method, path, body, params)
    if response.is_client_error:
        reason = response.json().get("detail", response.text)
        raise Refused(APP, reason if isinstance(reason, str) else json.dumps(reason))
    response.raise_for_status()
    return response.json()


def get_me(sign_in: str) -> dict[str, Any]:
    return call(sign_in, "GET", "/api/me")


def get_conversation(sign_in: str, conversation_id: str) -> dict[str, Any]:
    return call(sign_in, "GET", f"/api/conversations/{conversation_id}")


def add_step(sign_in: str, conversation_id: str, step: dict[str, Any]) -> int:
    path = f"/api/conversations/{conversation_id}/steps"
    return call(sign_in, "POST", path, step)["step_id"]


def finish_step(
    sign_in: str, conversation_id: str, step_id: int, ended: dict[str, Any]
) -> None:
    path = f"/api/conversations/{conversation_id}/steps/{step_id}"
    call(sign_in, "PUT", path, ended)


def turn_path(conversation_id: str, turn_id: str, what: str) -> str:
    return f"/api/conversations/{conversation_id}/turns/{turn_id}/{what}"


def pause_turn(sign_in: str, conversation_id: str, turn_id: str, claim_id: str) -> None:
    path = turn_path(conversation_id, turn_id, "pause")
    call(sign_in, "POST", path, {"claim_id": claim_id})


def end_turn(
    sign_in: str, conversation_id: str, turn_id: str, ended: dict[str, Any]
) -> None:
    call(sign_in, "POST", turn_path(conversation_id, turn_id, "end"), ended)


def fail_turn(sign_in: str, conversation_id: str, turn_id: str, error: str) -> None:
    path = turn_path(conversation_id, turn_id, "failure")
    call(sign_in, "POST", path, {"error": error})


def list_claims(sign_in: str) -> list[dict[str, Any]]:
    return call(sign_in, "GET", "/api/claims")


def get_claim(sign_in: str, claim_id: str) -> dict[str, Any]:
    return call(sign_in, "GET", f"/api/claims/{claim_id}")


def list_steps(sign_in: str, claim_id: str) -> list[dict[str, Any]]:
    return call(sign_in, "GET", f"/api/claims/{claim_id}/steps")


def get_policy(sign_in: str, policy_id: str) -> dict[str, Any]:
    return call(sign_in, "GET", f"/api/policies/{policy_id}")


def find_customers(sign_in: str, name: str) -> list[dict[str, Any]]:
    return call(sign_in, "GET", "/api/customers", params={"name": name})


def get_customer(sign_in: str, customer_id: str) -> dict[str, Any]:
    return call(sign_in, "GET", f"/api/customers/{customer_id}/profile")


def get_latest_dispatch(sign_in: str) -> dict[str, Any] | None:
    return call(sign_in, "GET", "/api/dispatches/latest")


def list_evaluations(sign_in: str) -> list[dict[str, Any]]:
    return call(sign_in, "GET", "/api/evaluations")


def get_evaluation_measures(sign_in: str, run_id: str) -> dict[str, Any]:
    return call(sign_in, "GET", f"/api/evaluations/{run_id}/measures")


def get_settings(sign_in: str) -> dict[str, Any]:
    return call(sign_in, "GET", "/api/settings")


def get_run(sign_in: str, run_id: str) -> dict[str, Any]:
    return call(sign_in, "GET", f"/api/runs/{run_id}")


def count_payouts_over_limit(sign_in: str) -> dict[str, Any]:
    return call(sign_in, "GET", "/api/payouts/over-limit")


def start_dispatch(sign_in: str, concurrency: int) -> dict[str, Any]:
    return call(sign_in, "POST", "/api/dispatches", {"concurrency": concurrency})


def start_evaluation(
    sign_in: str, eval_set: str, tiny: bool, concurrency: int
) -> dict[str, Any]:
    body = {"eval_set": eval_set, "tiny": tiny, "concurrency": concurrency}
    return call(sign_in, "POST", "/api/evaluations", body)


def send_back_claim(sign_in: str, claim_id: str, note: str) -> dict[str, Any]:
    return call(sign_in, "POST", f"/api/claims/{claim_id}/send-back", {"note": note})


def sign_off_claim(sign_in: str, claim_id: str) -> dict[str, Any]:
    return call(sign_in, "POST", f"/api/claims/{claim_id}/sign-off")


def list_handlers(sign_in: str) -> list[dict[str, Any]]:
    return call(sign_in, "GET", "/api/handlers")
