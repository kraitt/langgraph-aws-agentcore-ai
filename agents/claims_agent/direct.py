"""The direct route to the claim agent's tools, with no Gateway: the app with its key,
and the context layer over MCP."""

import json
import os
from typing import Any

from agents.claims_agent import api, mcp_client
from agents.claims_agent.harness import Refused

CONTEXT_URL = "http://127.0.0.1:8006/mcp"  # Or UNDERCOVER_CONTEXT's address.
OPERATIONS = {
    "get_claim": ("GET", "/api/claims/{claim_id}"),
    "get_policy": ("GET", "/api/policies/{policy_id}"),
    "get_claim_history": ("GET", "/api/customers/{customer_id}"),
    "calculate_payout": ("POST", "/api/claims/{claim_id}/payout"),
    "record_decision": ("POST", "/api/claims/{claim_id}/decision"),
    "pay_claim": ("POST", "/api/claims/{claim_id}/payment"),
}


def app(operation: str, inputs: dict[str, Any]) -> Any:
    """Call one of the app's operations, with the inputs its path doesn't take as the
    request's body."""
    method, path = OPERATIONS[operation]
    body = {name: given for name, given in inputs.items() if f"{{{name}}}" not in path}
    response = api.request(method, path.format(**inputs), body or None)
    if response.is_client_error:
        reason = response.json()["detail"]
        raise Refused(
            "the app", reason if isinstance(reason, str) else json.dumps(reason)
        )
    response.raise_for_status()
    return response.json()


def context(tool: str, inputs: dict[str, Any]) -> Any:
    """Call one of the context layer's tools."""
    url = os.getenv("UNDERCOVER_CONTEXT", CONTEXT_URL)
    try:
        return json.loads(mcp_client.call(url, tool, inputs))
    except (mcp_client.ToolFailed, mcp_client.ServerRefused) as exc:
        raise Refused("the context layer", str(exc)) from exc


def name(tool: str) -> str:
    """What a tool is called on this route: its own name."""
    return tool
