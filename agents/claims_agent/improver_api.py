"""The backend's operations for rounds of improvement, the only way the improver
reaches the backend. Nothing but the improver imports this module, so the claim
agent, its tools, the dispatcher and the service have no way to the scores, the
rounds or the handlers' decisions.

Each function is the backend operation of the same name, and raises Refused when
the backend refuses it.
"""

from typing import Any

from agents.claims_agent import api


class Refused(Exception):
    """The backend refused an operation: its status code and its reason."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(f"Error {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its reply, raising Refused on an error."""
    response = api.request(method, path, body)
    if not response.is_success:
        try:
            detail = str(response.json()["detail"])
        except (ValueError, KeyError, TypeError):
            detail = response.text
        raise Refused(response.status_code, detail)
    return response.json()


def rounds(round_id: str, rest: str = "") -> str:
    return f"/api/improver/rounds/{round_id}{rest}"


def get_instructions() -> str:
    return call("GET", "/api/instructions/improver")["instructions"]


def get_recipe(version: int) -> str:
    return call("GET", f"/api/improver/recipes/{version}")["recipe"]


def get_round(round_id: str) -> dict[str, Any]:
    return call("GET", f"/api/rounds/{round_id}")


def read_results(round_id: str) -> dict[str, Any]:
    return call("GET", rounds(round_id, "/results"))


def record_proposal(round_id: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    body = {"tool": tool, "args": args}
    return call("POST", rounds(round_id, "/proposal"), body)


def create_version(round_id: str, change: dict[str, Any]) -> dict[str, Any]:
    return call("POST", rounds(round_id, "/version"), change)


def check_evaluations(round_id: str) -> dict[str, Any]:
    return call("POST", rounds(round_id, "/evaluations"))


def decide_version(round_id: str) -> dict[str, Any]:
    return call("POST", rounds(round_id, "/verdict"))


def create_recipe(round_id: str, recipe: str, reason: str) -> dict[str, Any]:
    body = {"recipe": recipe, "reason": reason}
    return call("POST", rounds(round_id, "/recipe"), body)


def record_improver_call(round_id: str, usage: dict[str, Any]) -> None:
    call("POST", rounds(round_id, "/model-calls"), dict(usage))


def finish_round(round_id: str) -> dict[str, Any]:
    return call("POST", rounds(round_id, "/finish"))


def fail_round(round_id: str, reason: str) -> dict[str, Any]:
    return call("POST", rounds(round_id, "/failure"), {"reason": reason})


def hear_from_round(round_id: str) -> None:
    call("POST", rounds(round_id, "/word"))
