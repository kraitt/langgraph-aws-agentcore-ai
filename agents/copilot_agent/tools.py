"""The Copilot's tools. Each acts as the handler whose turn it is, with the sign-in it
reads from the graph's context, never from anything the model wrote. Each tool's card
has a kind, which the sidebar gives its own icon."""

import json
import os
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.tools import BaseTool, tool
from langgraph.prebuilt import ToolRuntime

from agents.copilot_agent import api, criteria, gateway, mcp_client, waiting
from agents.copilot_agent.harness import Refused

CONTEXT_URL = "http://127.0.0.1:8006/mcp"  # Or UNDERCOVER_CONTEXT's address.
STEP_TEXT = 1500  # The most of each of the agent's steps on a claim the model reads.
KINDS = {
    "list_claims": "claims",
    "get_claim": "claims",
    "list_claim_steps": "claims",
    "needs_a_handler": "claims",
    "get_policy": "customers",
    "find_customers": "customers",
    "get_customer": "customers",
    "get_latest_dispatch": "work",
    "list_evaluations": "work",
    "get_settings": "work",
    "wait_for_work": "work",
    "start_dispatch": "action",
    "start_evaluation": "action",
    "send_back": "action",
    "sign_off": "action",
    "sign_off_claim": "action",
    "check_success_criteria": "action",
    "search_memory": "memory",
}
type EvalSet = Literal["evaluation", "held_out"]
type Kind = Literal["claims", "customers", "context", "work", "memory", "action"]


@dataclass(frozen=True)
class SignIn:
    """Who the Copilot works for on a turn: the handler's sign-in, which is never
    saved, the handler our app says it belongs to, and the turn."""

    token: str = field(repr=False)
    handler: dict[str, Any]
    conversation_id: str
    turn_id: str


Runtime = ToolRuntime[SignIn]


def text(answer: Any) -> str:
    """An answer as JSON for the model."""
    return json.dumps(answer, indent=2, ensure_ascii=False)


def own_name(name: str) -> str:
    """A tool's own name, without the Gateway's target."""
    return name.rsplit("___", 1)[-1]


def kind(name: str) -> Kind:
    """The kind of a tool's card: the context layer's tools are the ones not listed."""
    return KINDS.get(own_name(name), "context")  # type: ignore[return-value]


def needing(claims: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The claims that need a handler now, from the whole queue."""

    def brief(claim: dict[str, Any]) -> dict[str, Any]:
        keep = ("claim_id", "customer_name", "claim_type", "decision", "payout")
        return {name: claim[name] for name in keep}

    def where(test: Any) -> list[dict[str, Any]]:
        return [brief(claim) for claim in claims if test(claim)]

    return {
        "held_for_sign_off": where(lambda c: c["status"] == "awaiting_sign_off"),
        "referred": where(
            lambda c: c["status"] == "decided" and c["decision"] == "refer"
        ),
        "left_for_a_handler": where(lambda c: c["status"] == "left_for_handler"),
        "sent_back_not_yet_worked": where(lambda c: c["status"] == "sent_back"),
    }


def trimmed_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The agent's steps, each cut to a length the model can read many of."""
    return [
        {**step, "content": step["content"][:STEP_TEXT]}
        if len(step["content"]) > STEP_TEXT
        else step
        for step in steps
    ]


def lookups() -> list[BaseTool]:
    """The reads of our records, each as the handler."""
    return [*claim_lookups(), *other_lookups()]


def claim_lookups() -> list[BaseTool]:
    """The reads of the queue and its claims."""

    @tool
    def list_claims(runtime: Runtime) -> str:
        """List every claim in the queue, in order, with where it stands, its decision
        and payout, and what has been paid."""
        return text(api.list_claims(runtime.context.token))

    @tool
    def get_claim(claim_id: str, runtime: Runtime) -> str:
        """Get a claim in full: the customer's story, items and documents, the
        decision with its payout, reason, section and calculation, any decisions sent
        back with their notes, the sign-off and the payment."""
        return text(api.get_claim(runtime.context.token, claim_id))

    @tool
    def list_claim_steps(claim_id: str, runtime: Runtime) -> str:
        """List the agent's steps on a claim, in order: what it read, looked up,
        worked out and decided, and anything refused."""
        steps = api.list_steps(runtime.context.token, claim_id)
        return text(trimmed_steps(steps))

    @tool
    def needs_a_handler(runtime: Runtime) -> str:
        """Find the claims in the queue that need a handler now: payouts held for a
        sign-off, claims referred or left for a handler, and claims sent back that
        the agent hasn't taken up yet."""
        return text(needing(api.list_claims(runtime.context.token)))

    return [list_claims, get_claim, list_claim_steps, needs_a_handler]


def other_lookups() -> list[BaseTool]:
    """The reads of policies, customers, the agent's work and the settings."""

    @tool
    def get_policy(policy_id: str, runtime: Runtime) -> str:
        """Get a policy: its plan, add-ons, purchase date, covered trip and
        travelers."""
        return text(api.get_policy(runtime.context.token, policy_id))

    @tool
    def find_customers(name: str, runtime: Runtime) -> str:
        """Find customers whose name holds every word given, each with their
        policies, earlier claims and claims in our queue."""
        return text(api.find_customers(runtime.context.token, name))

    @tool
    def get_customer(customer_id: str, runtime: Runtime) -> str:
        """Get a customer by id, with their policies, earlier claims and claims in
        our queue."""
        return text(api.get_customer(runtime.context.token, customer_id))

    @tool
    def get_latest_dispatch(runtime: Runtime) -> str:
        """Get the latest dispatch: its claim agents, model, state, cost and time,
        each of its claims, and its summary once it has finished."""
        return text(api.get_latest_dispatch(runtime.context.token))

    @tool
    def list_evaluations(runtime: Runtime) -> str:
        """List the evaluations, newest first, each with its set, whether it was the
        five tiny claims, its state and its measures."""
        return text(api.list_evaluations(runtime.context.token))

    @tool
    def get_settings(runtime: Runtime) -> str:
        """Get our settings: the approval limit, the objectives, and the claim agents
        at once for an evaluation, with who last changed each."""
        return text(api.get_settings(runtime.context.token))

    return [
        get_policy,
        find_customers,
        get_customer,
        get_latest_dispatch,
        list_evaluations,
        get_settings,
    ]


def context_tools(sign_in: str) -> list[BaseTool]:
    """The context layer's seven tools, on the claim agent's route: through the
    Gateway with the handler's sign-in, which may use only its context layer's tools,
    or straight to the context layer."""
    url = os.getenv("UNDERCOVER_GATEWAY_URL")
    if url:
        signed = gateway.Bearer(sign_in)
        return mcp_client.tools(url, signed, f"{gateway.CONTEXT}___")
    return mcp_client.tools(os.getenv("UNDERCOVER_CONTEXT", CONTEXT_URL), None)


def in_words(names: list[str]) -> str:
    """Names as a list in words, such as "Dana Whitfield and Priya Raman"."""
    *others, last = names
    return f"{', '.join(others)} and {last}" if others else last


def check_sign_off(sign_in: SignIn, claim_id: str) -> dict[str, Any]:
    """The claim, once code has checked that it waits for a sign-off and that the
    handler may give it, or Refused in our app's own words."""
    claim = api.get_claim(sign_in.token, claim_id)
    if claim["status"] != "awaiting_sign_off":
        raise Refused(api.APP, f"Claim {claim_id} isn't waiting for a sign-off.")
    if not sign_in.handler["can_approve_over_limit"]:
        held = (
            "a payment the Gateway refused"
            if claim["payment_refused"]
            else f"payouts over ${claim['approval_limit']:,.2f}"
        )
        handlers = api.list_handlers(sign_in.token)
        able = in_words([h["name"] for h in handlers if h["can_approve_over_limit"]])
        raise Refused(api.APP, f"You can't sign off {held}. {able} can.")
    return claim


def agents_at_once(sign_in: str, concurrency: int | None) -> int:
    """The claim agents the handler asked for, or the number in our settings."""
    return concurrency or api.get_settings(sign_in)["round_concurrency"]


def actions() -> list[BaseTool]:
    """What the Copilot does for the handler, each as them."""

    @tool
    def start_dispatch(runtime: Runtime, concurrency: int | None = None) -> str:
        """Start a dispatch, which works the queue, with this many claim agents at
        once, from 1 to 25, or our settings' number when the handler gives none.
        Returns the dispatch's run id, to wait on."""
        token = runtime.context.token
        agents = agents_at_once(token, concurrency)
        started = api.start_dispatch(token, agents)
        return text({**started, "claim_agents": agents})

    @tool
    def start_evaluation(
        eval_set: EvalSet,
        tiny: bool,
        runtime: Runtime,
        concurrency: int | None = None,
    ) -> str:
        """Start an evaluation of the evaluation set or the held-out set, whole or its
        five tiny claims, with this many claim agents at once, or our settings' number
        when the handler gives none. Returns its run id, to wait on."""
        token = runtime.context.token
        agents = agents_at_once(token, concurrency)
        started = api.start_evaluation(token, eval_set, tiny, agents)
        return text({**started, "claim_agents": agents})

    @tool
    def wait_for_work(run_id: str, runtime: Runtime) -> str:
        """Wait for a dispatch or an evaluation you started to finish, up to 15
        minutes, then get what it did: a dispatch's summary with the claims that need
        a handler now, or an evaluation's measures."""
        return text(outcome(runtime.context.token, run_id))

    @tool
    def send_back(claim_id: str, note: str, runtime: Runtime) -> str:
        """Send a decision held for a sign-off back to the agent, with a note of up to
        1,000 characters saying what to look at again. The agent then decides the
        claim again."""
        sent = api.send_back_claim(runtime.context.token, claim_id, note)
        return text({"claim_id": sent["claim_id"], "status": sent["status"]})

    @tool(response_format="content_and_artifact")
    def sign_off(claim_id: str, runtime: Runtime) -> tuple[str, dict[str, str]]:
        """Sign off a payout held for a sign-off, which pays it. The handler is asked
        to confirm on a card first, and nothing is paid until they do."""
        check_sign_off(runtime.context, claim_id)
        asked = f"Asked the handler to confirm the sign-off of {claim_id} on a card."
        return asked, {"confirm": claim_id}

    @tool
    def check_success_criteria(runtime: Runtime) -> str:
        """Check the three success criteria we agreed: start an evaluation of the
        whole held-out set, wait for it, and work out each figure from our records.
        Returns a table to give as it is, and whether all three are met."""
        return text(criteria.check(runtime.context.token))

    return [
        start_dispatch,
        start_evaluation,
        wait_for_work,
        send_back,
        sign_off,
        check_success_criteria,
    ]


def outcome(sign_in: str, run_id: str) -> dict[str, Any]:
    """What a run did once it's done, or why it has no results yet."""
    run = waiting.wait(sign_in, run_id)
    why_not = waiting.unfinished(run)
    found: dict[str, Any] = {"run": waiting.name(run), "status": run["status"]}
    if why_not:
        return {**found, "no_results": why_not}
    if run["kind"] == "dispatch":
        claims = api.list_claims(sign_in)
        return {**found, "summary": run["summary"], "needs_a_handler": needing(claims)}
    evaluation = api.get_evaluation_measures(sign_in, run_id)
    return {**found, **{key: evaluation[key] for key in ["measures", "not_completed"]}}
