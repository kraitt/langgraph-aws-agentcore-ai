"""The UnderCover backend's API, the only way the agent reaches claims and documents.
Every request carries the agent's token, asked for as the request is sent, since it's
renewed while the agent works.

Each named function is the backend operation of the same name, but for still_going,
which asks for the run.
"""

import os
from collections.abc import Mapping
from typing import Any, Literal

import httpx

from agents.claims_agent import identity

BACKEND_URL = "http://localhost:8000"  # Or UNDERCOVER_API's address.
BACKEND_TIMEOUT = 30
FINISH_TIMEOUT = 90  # What waits for the judge waits for its 60 seconds.

Document = Literal["policy_wording", "claims_manual"]
EvalSet = Literal["evaluation", "held_out"]


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    url = os.getenv("UNDERCOVER_API", BACKEND_URL)
    return httpx.Client(base_url=url, timeout=BACKEND_TIMEOUT)


def finisher() -> httpx.Client:
    """Return a client for what waits for the judge: a claim's judging, and finishing a
    run. On AWS that has an address of its own, since API Gateway, at UNDERCOVER_API,
    ends any request at 30 seconds."""
    url = os.getenv("UNDERCOVER_FINISH_API") or os.getenv("UNDERCOVER_API", BACKEND_URL)
    return httpx.Client(base_url=url, timeout=FINISH_TIMEOUT)


def signed() -> dict[str, str]:
    """The headers that carry the agent's token as it is now."""
    return {"Authorization": f"Bearer {identity.token()}"}


def request(
    method: str, path: str, body: dict[str, Any] | None = None
) -> httpx.Response:
    headers = signed()
    with backend() as client:
        return client.request(method, path, json=body, headers=headers)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its reply, raising on an error."""
    response = request(method, path, body)
    response.raise_for_status()
    return response.json()


def is_handler(sign_in: str) -> bool:
    """Whether the app takes a token as a handler's."""
    with backend() as client:
        headers = {"Authorization": f"Bearer {sign_in}"}
        response = client.get("/api/me", headers=headers)
    if response.status_code == httpx.codes.UNAUTHORIZED:
        return False
    response.raise_for_status()
    return True


def health() -> dict[str, str]:
    return call("GET", "/api/health")


def list_claims() -> list[dict[str, Any]]:
    return call("GET", "/api/claims")


def get_claim(claim_id: str) -> dict[str, Any]:
    return call("GET", f"/api/claims/{claim_id}")


def start_claim(claim_id: str, thread_id: str) -> dict[str, Any]:
    return call("POST", f"/api/claims/{claim_id}/start", {"thread_id": thread_id})


def take_claim(claim_id: str, resuming: bool) -> dict[str, Any] | None:
    """Take a sent-back claim, or None when another caller got it first."""
    response = request("POST", f"/api/claims/{claim_id}/take", {"resuming": resuming})
    if response.status_code == httpx.codes.CONFLICT:
        return None
    response.raise_for_status()
    return response.json()


def hear_from_claim(claim_id: str) -> None:
    call("POST", f"/api/claims/{claim_id}/word")


def add_step(claim_id: str, thread_id: str, step: dict[str, str]) -> None:
    call("POST", f"/api/claims/{claim_id}/steps", {"thread_id": thread_id, **step})


def fail_claim(claim_id: str, thread_id: str, error: str) -> dict[str, Any]:
    body = {"thread_id": thread_id, "error": error}
    return call("POST", f"/api/claims/{claim_id}/failure", body)


def record_model_call(
    claim_id: str, thread_id: str, run_id: str | None, usage: Mapping[str, Any]
) -> None:
    body = {"thread_id": thread_id, "run_id": run_id, **usage}
    call("POST", f"/api/claims/{claim_id}/model-calls", body)


def record_work_time(
    claim_id: str, thread_id: str, run_id: str | None, started_at: str, seconds: float
) -> None:
    body = {
        "thread_id": thread_id,
        "run_id": run_id,
        "started_at": started_at,
        "seconds": seconds,
    }
    call("POST", f"/api/claims/{claim_id}/work-times", body)


def refer(claim_id: str, reason: str, section: str, decided_by: str) -> None:
    body = {
        "decision": "refer",
        "payout": 0,
        "reason": reason,
        "section": section,
        "decided_by": decided_by,
    }
    call("POST", f"/api/claims/{claim_id}/decision", body)


def hold_payment(claim_id: str, reason: str) -> dict[str, Any]:
    return call("POST", f"/api/claims/{claim_id}/hold", {"reason": reason})


def get_current_version() -> dict[str, Any]:
    return call("GET", "/api/configuration/current")


def get_version(version: int) -> dict[str, Any]:
    return call("GET", f"/api/configuration/versions/{version}")


def list_sections(document: Document) -> list[dict[str, Any]]:
    return call("GET", f"/api/documents/{document}/sections")


def create_evaluation(
    run_id: str,
    eval_set: EvalSet,
    tiny: bool,
    concurrency: int,
    settings: Mapping[str, object],
) -> dict[str, Any]:
    body = {
        "run_id": run_id,
        "eval_set": eval_set,
        "tiny": tiny,
        "concurrency": concurrency,
        **settings,
    }
    return call("POST", "/api/runs/evaluation", body)


def set_run_claims(run_id: str, claim_ids: list[str]) -> None:
    call("PUT", f"/api/runs/{run_id}/claims", {"claim_ids": claim_ids})


def get_run(run_id: str) -> dict[str, Any]:
    return call("GET", f"/api/runs/{run_id}")


def still_going(run_id: str) -> bool:
    """Whether a run is running, and no handler has cancelled it."""
    run = get_run(run_id)
    return run["status"] == "running" and not run["cancelling"]


def wait_for_judge(path: str) -> httpx.Response:
    """Post what waits for the judge, and return the reply, raising on an error."""
    headers = signed()
    with finisher() as client:
        response = client.post(path, headers=headers)
    response.raise_for_status()
    return response


def judge_claim(claim_id: str) -> None:
    """Have an evaluation's decided claim judged. The reply is empty, so the agent never
    learns how it did."""
    wait_for_judge(f"/api/claims/{claim_id}/judging")


def finish_run(run_id: str) -> dict[str, Any]:
    return wait_for_judge(f"/api/runs/{run_id}/finish").json()


def stop_run(run_id: str, reason: str) -> dict[str, Any]:
    return call("POST", f"/api/runs/{run_id}/stop", {"reason": reason})


def hear_from_run(run_id: str) -> None:
    call("POST", f"/api/runs/{run_id}/word")
