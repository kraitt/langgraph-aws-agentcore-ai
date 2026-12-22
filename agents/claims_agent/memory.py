"""What UnderCover remembers of each customer: what it saves once a claim is decided,
and what a search finds. The claim's story and documents stay on the claim."""

import logging
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from agents.claims_agent import harness

NAME = "memory"
log = logging.getLogger(__name__)


def events(claim: dict[str, Any]) -> dict[str, BaseMessage]:
    """The two events a decided claim saves: the claim, as the customer's message, and
    the decision, as the agent's."""
    items = "; ".join(
        f"{item['description']}, ${item['amount']:,.2f}" for item in claim["items"]
    )
    its_claim = (
        f"{claim['summary']}. Benefit claimed: {claim['claim_type']}."
        f" Date: {claim['incident_date']}. Place: {claim['incident_location']}."
        f" Items claimed: {items}."
    )
    its_decision = (
        f"Decision: {claim['decision']}. Payout: ${claim['payout']:,.2f}."
        f" Section: {claim['section']}. Reason: {claim['reason']}"
    )
    return {"claim": HumanMessage(its_claim), "decision": AIMessage(its_decision)}


def save(store: harness.BaseStore, claim: dict[str, Any]) -> dict[str, str] | None:
    """Save a decided claim under its customer, and return what was saved. A save that
    fails is only logged."""
    saved = events(claim)
    try:
        for key, message in saved.items():
            namespace = (claim["customer_id"], claim["claim_id"])
            store.put(namespace, key, {"message": message})
    except Exception as exc:
        error = harness.error_text(exc)
        log.warning("Claim %s isn't in memory: %s", claim["claim_id"], error)
        return None
    return {key: message.text for key, message in saved.items()}


def search(store: harness.BaseStore, claim: dict[str, Any], query: str) -> list[str]:
    """What we remember about a claim's customer from their earlier claims."""
    customer = claim["customer_id"]
    its_summary = f"/customers/{customer}/claims/{claim['claim_id']}"
    try:
        found = store.search(("customers", customer), query=query)
    except Exception as exc:
        raise harness.Refused(NAME, harness.error_text(exc)) from exc
    return [
        item.value["content"]
        for item in found
        if its_summary not in [at.rstrip("/") for at in item.value["namespaces"]]
    ]
