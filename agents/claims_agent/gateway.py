"""The route to the claim agent's tools through the AgentCore Gateway: the app's and
the context layer's tools over MCP, each request with the caller's access token, which
the Gateway checks with Cognito: the claim agent's own here, and a handler's when the
Copilot asks.
"""

import json
import os
import re
from collections.abc import Callable
from typing import Any

import httpx

from agents.claims_agent import identity, mcp_client
from agents.claims_agent.harness import Refused

NAME = "the Gateway"
APP = "undercover-app"
CONTEXT = "undercover-context"
APP_OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}
APP_REFUSED = re.compile(r"API request failed with status: 4\d\d - (.*)", re.DOTALL)


class Bearer(httpx.Auth):
    """Put the caller's access token on each request. It's asked for as the request is
    sent, since the agent's may be renewed while it works."""

    def __init__(self, token: Callable[[], str]) -> None:
        self.token = token

    def auth_flow(self, request: httpx.Request):
        request.headers["Authorization"] = f"Bearer {self.token()}"
        yield request


def call(target: str, tool: str, inputs: dict[str, Any]) -> Any:
    """Call a target's tool through the Gateway as the agent. The Gateway's own
    refusals are raised."""
    url = os.environ["UNDERCOVER_GATEWAY_URL"]
    signed = Bearer(identity.token)
    try:
        return json.loads(mcp_client.call(url, f"{target}___{tool}", inputs, signed))
    except mcp_client.ServerRefused as exc:
        raise Refused(NAME, str(exc)) from exc


def app(operation: str, inputs: dict[str, Any]) -> Any:
    """Call one of the app's operations."""
    try:
        return call(APP, operation, inputs)
    except mcp_client.ToolFailed as exc:
        found = APP_REFUSED.search(str(exc))
        if not found:
            raise
        raise Refused("the app", detail(found[1])) from exc


def context(tool: str, inputs: dict[str, Any]) -> Any:
    """Call one of the context layer's tools."""
    try:
        return call(CONTEXT, tool, inputs)
    except mcp_client.ToolFailed as exc:
        raise Refused("the context layer", str(exc)) from exc


def detail(reply: str) -> str:
    """The app's own reason, from its reply to a request it refused."""
    try:
        reason = json.loads(reply)["detail"]
    except (ValueError, KeyError, TypeError):
        return reply
    return reason if isinstance(reason, str) else json.dumps(reason)


def name(tool: str) -> str:
    """What the Gateway calls a tool."""
    return f"{APP if tool in APP_OPERATIONS else CONTEXT}___{tool}"
