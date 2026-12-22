"""The claim agent's tools, built for each claim. Each is a thin layer over a tool on
the claim's route, the Gateway or the app itself, and fills in what the agent already
knows, so the model acts only on its own claim and its own customer's data."""

import json
import os
from typing import Any, Literal, Protocol

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from agents.claims_agent import direct, gateway, harness, memory
from agents.claims_agent.api import Document

GATEWAY = gateway.NAME
SEARCH_MEMORY = "search_memory"  # The one tool that no route has.

Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]


class Line(BaseModel):
    """One covered item or expense on a claim."""

    description: str = Field(description="What the item or expense is")
    amount: float = Field(
        description="The total claimed for the line in US dollars, before any limits."
        " For several items, the total for all of them"
    )
    quantity: int = Field(
        default=1,
        ge=1,
        description="How many separate items the line holds, such as 3 for three"
        " shirts. A pair or a set is one item",
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description=(
            "item: a belonging, or a pair or set that counts as one item. "
            "electronics: only a phone, tablet, laptop, camera or its lens, e-reader"
            " or smartwatch; any other device is an item. "
            "cash: cash that was lost or stolen. "
            "expense: any other cost with a receipt, such as a medical bill, a meal,"
            " a taxi, a fee or a prepaid trip cost. "
            "hotel: a hotel during a trip delay. "
            "meals_without_receipts: meals during a trip delay with no receipts."
        )
    )
    nights: int = Field(default=0, description="For a hotel, the number of nights")
    hours: float = Field(
        default=0, description="For meals without receipts, the length of the delay"
    )


type Answered = tuple[str, dict[str, str]]  # For the model, and the step to record.


class Route(Protocol):
    """A way to the app's operations and the context layer's tools: through the
    Gateway, or straight to each."""

    def app(self, operation: str, inputs: dict[str, Any]) -> Any:
        """Call one of the app's operations."""
        ...

    def context(self, tool: str, inputs: dict[str, Any]) -> Any:
        """Call one of the context layer's tools."""
        ...

    def name(self, tool: str) -> str:
        """What a tool is called on this route."""
        ...


def route() -> Route:
    """The Gateway when UNDERCOVER_GATEWAY_URL is set, and the app itself otherwise."""
    return gateway if os.getenv("UNDERCOVER_GATEWAY_URL") else direct


def text(answer: Any) -> str:
    """An answer as JSON for the model, with every character as it stands."""
    return json.dumps(answer, indent=2, ensure_ascii=False)


def claim_text(claim: dict[str, Any]) -> str:
    """A claim as the model and the security check both read it, without what handlers
    said when they sent it back: the model gets that as a message, and the check reads
    only what the customer wrote."""
    hidden = {"sent_back", "held"}
    return text({name: part for name, part in claim.items() if name not in hidden})


def claim_tools(
    claim: dict[str, Any],
    route: Route,
    maker: str,
    store: harness.BaseStore | None = None,
) -> list[BaseTool]:
    """The tools for working one claim, on a route, with who its decision is by and
    the memory of its customer, if any."""
    found = [*app_tools(claim, route, maker), *context_tools(route)]
    return [*found, memory_tool(claim, store)] if store else found


def memory_tool(claim: dict[str, Any], store: harness.BaseStore) -> BaseTool:
    """The search of what we remember about the claim's customer, and no other."""

    @tool(response_format="content_and_artifact")
    def search_memory(query: str) -> Answered:
        """Search what we remember about this claim's customer from their earlier
        claims."""
        found = memory.search(store, claim, query)
        content = json.dumps({"query": query, "found": found})
        step = {"kind": "memory_search", "name": SEARCH_MEMORY, "content": content}
        return text(found), step

    return search_memory


def look_up(route: Route, tool: str, asked: dict[str, Any]) -> Answered:
    """Ask the context layer, with the lookup as the step to record."""
    answer = route.context(tool, asked)
    found = {"tool": tool, "asked": asked, "answer": answer}
    return text(answer), {"kind": "lookup", "name": tool, "content": json.dumps(found)}


def context_tools(route: Route) -> list[BaseTool]:
    """The context layer's tools, with the names and inputs they have there."""

    @tool(response_format="content_and_artifact")
    def lookup_term(term: str) -> Answered:
        """Look up a term the policy wording defines, with the sections it comes
        from."""
        return look_up(route, "lookup_term", {"term": term})

    @tool(response_format="content_and_artifact")
    def describe_fields(
        record: Literal["claim", "policy", "previous_claim"],
    ) -> Answered:
        """Describe what each field means in a claim, a policy or a previous claim."""
        return look_up(route, "describe_fields", {"record": record})

    @tool(response_format="content_and_artifact")
    def get_plan(plan: Literal["economy", "premium", "first"]) -> Answered:
        """Get a plan's limits, waiting periods and deductible, and the add-ons."""
        return look_up(route, "get_plan", {"plan": plan})

    @tool(response_format="content_and_artifact")
    def get_claim_rules() -> Answered:
        """Get the filing window, look-back, repeat claims and meals rules."""
        return look_up(route, "get_claim_rules", {})

    @tool(response_format="content_and_artifact")
    def search_reference_data(query: str) -> Answered:
        """Find outside events, places and products whose facts hold every word of a
        query, such as a named storm, a strike, a dive site or a device."""
        return look_up(route, "search_reference_data", {"query": query})

    @tool(response_format="content_and_artifact")
    def search_documents(query: str) -> Answered:
        """Find the sections of the policy wording and the claims manual that hold
        every word of a query."""
        return look_up(route, "search_documents", {"query": query})

    @tool(response_format="content_and_artifact")
    def read_section(document: Document, number: int) -> Answered:
        """Read one numbered section of the policy wording or the claims manual in
        full."""
        asked = {"document": document, "number": number}
        return look_up(route, "read_section", asked)

    return [
        lookup_term,
        describe_fields,
        get_plan,
        get_claim_rules,
        search_reference_data,
        search_documents,
        read_section,
    ]


def app_tools(claim: dict[str, Any], route: Route, maker: str) -> list[BaseTool]:
    """The app's tools, for the one claim."""
    its_claim = {"claim_id": claim["claim_id"]}
    its_policy = {"policy_id": claim["policy_id"]}
    its_customer = {"customer_id": claim["customer_id"]}

    @tool
    def get_claim() -> str:
        """Get the claim in full: the story, the items claimed and the documents."""
        return claim_text(route.app("get_claim", its_claim))

    @tool
    def get_policy() -> str:
        """Get the claim's policy: the plan, add-ons, purchase date, covered trip and
        travelers."""
        return text(route.app("get_policy", its_policy))

    @tool
    def get_claim_history() -> str:
        """Get the customer's name and their earlier claims."""
        return text(route.app("get_claim_history", its_customer))

    @tool(parse_docstring=True)
    def calculate_payout(
        benefit: Benefit, lines: list[Line], paid_by_others: float = 0.0
    ) -> str:
        """Work out the payout on the claim with UnderCover's payout rules.

        Args:
            benefit: The benefit the claim is paid under
            lines: The covered items and expenses, one for each line of the claim, with
                any excluded ones left out. A pair or a set counts as one item
            paid_by_others: Anything a carrier, hotel or other party has paid or
                refunded for the same loss

        Returns:
            The calculation, the payout and whether it needs sign-off
        """
        worked_out = {
            "benefit": benefit,
            "lines": [line.model_dump() for line in lines],
            "paid_by_others": paid_by_others,
        }
        return text(route.app("calculate_payout", {**its_claim, **worked_out}))

    @tool
    def record_decision(
        decision: Literal["approve", "decline", "refer"],
        payout: float,
        reason: str,
        section: str,
    ) -> str:
        """Record the decision on the claim. An approve pays what calculate_payout
        came to, and a decline or refer has a payout of 0. The reason is two or three
        sentences, and the section is the one the decision rests on, such as "Section
        3, Trip Delay"."""
        decided = {
            "decision": decision,
            "payout": payout,
            "reason": reason,
            "section": section,
            "decided_by": maker,
        }
        return text(route.app("record_decision", {**its_claim, **decided}))

    return [
        get_claim,
        get_policy,
        get_claim_history,
        calculate_payout,
        record_decision,
    ]
