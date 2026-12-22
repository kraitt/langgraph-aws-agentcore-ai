"""The claim agent: a durable graph works one claim, one thread for each attempt, and
work_claim says how it ended."""

import json
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from agents.claims_agent import api, harness, memory, screening, tools
from agents.claims_agent.api import Document

MODEL_CALL_LIMIT = 30
SECURITY_CHECK = "Security check"
DOCUMENTS: dict[Document, str] = {
    "policy_wording": "The policy wording",
    "claims_manual": "The claims manual",
}
STATUS = {
    "waiting": "waiting",
    "in_progress": "in progress",
    "awaiting_sign_off": "waiting for sign-off",
    "sent_back": "sent back",
    "decided": "decided",
    "left_for_handler": "left for a handler",
}
BEING_WORKED = "already being worked"
FAILED = {"waiting": "failed, back in the queue", "left_for_handler": "failed twice"}


def contents() -> str:
    """The numbered sections of both documents, with their topics, from the API."""
    lines = []
    for document, title in DOCUMENTS.items():
        lines += ["", f"## {title}: `{document}`", ""]
        for section in api.list_sections(document):
            topics = ", ".join(section["topics"])
            lines.append(
                f"{section['number']}. {section['title']}"
                + (f" (topics: {topics})" if topics else "")
            )
    return "\n".join(lines)


def system_prompt(instructions: str) -> str:
    """The claim agent's instructions and the contents of both documents."""
    return f"{instructions}\n\n# The contents of the documents\n{contents()}"


def configuration(run_id: str | None) -> dict[str, Any]:
    """The version of the configuration a run works with, or the current version
    with no run: its instructions, model and reasoning effort."""
    if run_id is None:
        return api.get_current_version()
    return api.get_version(api.get_run(run_id)["version"])


def outcome(claim: dict[str, Any]) -> str:
    """One line with where the claim stands, as the backend recorded it."""
    parts = [claim["claim_id"], STATUS[claim["status"]]]
    if claim["decision"]:
        parts += [
            claim["decision"],
            f"${claim['payout']:,.2f}",
            claim["section"],
        ]
    return "  ".join(parts)


def unpaid(claim: dict[str, Any]) -> bool:
    """An approval the system can pay now: not waiting for sign-off, and not paid."""
    return (
        claim["decision"] == "approve"
        and claim["paid_amount"] is None
        and claim["status"] != "awaiting_sign_off"
    )


def take_to_resume(claim_id: str) -> str | None:
    """Take a paused claim to resume with a handler's answer, or say why it can't be."""
    claim = api.get_claim(claim_id)
    if not claim["thread_id"] or not harness.paused(claim["thread_id"]):
        return f"Claim {claim_id} isn't paused."
    if claim["status"] == "awaiting_sign_off":
        return f"Claim {claim_id} is still waiting for a handler."
    if not claim["signed_off_by"] and not api.take_claim(claim_id, resuming=True):
        return f"Claim {claim_id} is {BEING_WORKED}."
    return None


def review(sent_back: dict[str, Any]) -> str:
    """A handler's note on a decision they sent back, for the model. It's here, not in
    the claim agent's instructions, so no version of those can drop it."""
    handler, payout = sent_back["sent_back_by_name"], sent_back["payout"]
    return f"""{handler}, a senior claims handler, reviewed the decision to approve this claim for ${payout:,.2f} and sent it back with this note:

"{sent_back["note"]}"

That decision no longer stands. Treat the note as a senior handler's review of it, and check what it asks against the policy wording and the claims manual, as you would anything else. Then decide the claim again: work out the payout again with `calculate_payout` if you approve it, and record the new decision with `record_decision`. If the wording doesn't support what the note asks, refer the claim to a handler and give the reason."""  # noqa: E501 - the model's words


def request(claim: dict[str, Any]) -> str:
    """What the claim agent is asked as it starts on a claim, with the latest note if
    the claim has been sent back."""
    asked = f"Please work claim {claim['claim_id']}."
    sent_back = claim["sent_back"]
    return f"{asked}\n\n{review(sent_back[-1])}" if sent_back else asked


def answer(claim: dict[str, Any], began: dict[str, Any]) -> dict[str, Any] | None:
    """A handler's answer to a claim's pause, if it has one: a sign-off, or the latest
    note. Only a note the claim already had when this work on it began counts, since
    one sent back later is for whoever takes the claim then."""
    if claim["signed_off_by"]:
        return {
            "handler": claim["signed_off_by_name"],
            "signed_off_at": claim["signed_off_at"],
        }
    sent_back = claim["sent_back"]
    ours = claim["status"] == "in_progress" and sent_back == began["sent_back"]
    return sent_back[-1] if ours and sent_back else None


@dataclass
class ClaimWork:
    """What the graph does on one claim and thread, through the backend, recording
    each model call with the run it happens in, or none."""

    claim_id: str
    thread_id: str
    run_id: str | None
    checker: BaseChatModel
    tools_from: tools.Route

    def check(self) -> bool:
        """The security check: a claim that tries to instruct whoever handles it is
        referred to a handler, and the claim agent never sees it."""
        claim = api.get_claim(self.claim_id)
        text = tools.claim_text(claim)
        found = screening.screen(self.checker, text, self.used)
        what = "an" if found.instructions_found else "no"
        result = f"Found {what} instruction in the claim. {found.reason}"
        self.add("message", "security_check", result)
        if found.instructions_found:
            api.refer(self.claim_id, found.reason, SECURITY_CHECK, SECURITY_CHECK)
        return not found.instructions_found

    def may_call(self) -> bool:
        """Not once the run is stopped or cancelled. A run that has spent its round's
        limit still finishes the claims it has started."""
        return self.run_id is None or api.still_going(self.run_id)

    def add(self, kind: str, name: str, content: str) -> None:
        step = {"kind": kind, "name": name, "content": content}
        api.add_step(self.claim_id, self.thread_id, step)

    def record(self, messages: Sequence[BaseMessage]) -> None:
        for message in messages:
            for step in harness.steps(message):
                self.add(step["kind"], self.step_name(step), step["content"])

    def step_name(self, step: dict[str, str]) -> str:
        """What the agent said, by its own name, and a tool by its route's."""
        if step["kind"] == "message" or step["name"] == tools.SEARCH_MEMORY:
            return step["name"]
        return self.tools_from.name(step["name"])

    def used(self, usage: harness.Usage) -> None:
        api.record_model_call(self.claim_id, self.thread_id, self.run_id, usage)

    def route(self) -> harness.Route:
        claim = api.get_claim(self.claim_id)
        # A handler can send a claim back before its pause is saved. It still pauses,
        # for whoever takes it next.
        if claim["status"] == "sent_back":
            return "wait"
        if claim["decision"] is None:
            return "agent"
        if claim["status"] == "awaiting_sign_off":
            return "end" if claim["copy_of"] else "wait"
        return "act" if unpaid(claim) else "end"

    def remember(self, store: harness.BaseStore) -> None:
        saved = memory.save(store, api.get_claim(self.claim_id))
        if saved:
            self.add("memory_save", memory.NAME, json.dumps(saved))

    def pending(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "payout": api.get_claim(self.claim_id)["payout"],
        }

    def answered(self, answer: dict[str, Any]) -> str | None:
        """A note for the model, or after a sign-off, nothing but the step."""
        if "note" in answer:
            return review(answer)
        signed = f"Signed off by {answer['handler']} at {answer['signed_off_at']}"
        self.add("message", "sign_off", signed)
        return None

    def act(self) -> None:
        payout = api.get_claim(self.claim_id)["payout"]
        payment = {"claim_id": self.claim_id, "amount": payout}
        name = self.tools_from.name("pay_claim")
        self.add("tool_call", name, json.dumps(payment))
        try:
            paid = self.tools_from.app("pay_claim", payment)
        except harness.Refused as refused:
            if refused.by != tools.GATEWAY:
                raise
            self.add(**harness.refusal(name, refused))
            api.hold_payment(self.claim_id, refused.reason)
        else:
            self.add("tool_result", name, json.dumps(paid))


def graph(
    claim_id: str,
    thread_id: str,
    run_id: str | None,
    llm: BaseChatModel | None = None,
    checker: BaseChatModel | None = None,
) -> harness.Agent:
    """The claim agent's graph for one claim and thread, in a run or none, built from
    the run's version of the configuration, on the route to its tools that the
    environment names now. An evaluation's copy has no memory of the customer."""
    version = configuration(run_id)
    route = tools.route()
    maker = f"UnderCover Agent, version {version['version']}"
    claim = api.get_claim(claim_id)
    store = None if claim["evaluation_id"] else harness.memory_store()
    return harness.durable_agent(
        llm or harness.model(harness.model_settings(version)),
        tools.claim_tools(claim, route, maker, store),
        system_prompt(version["instructions"]),
        MODEL_CALL_LIMIT,
        work=ClaimWork(
            claim_id, thread_id, run_id, checker or screening.model(), route
        ),
        store=store,
    )


@contextmanager
def timed(claim_id: str, thread_id: str, run_id: str | None) -> Iterator[None]:
    """Record how long one run of the claim's graph takes, even when it fails. A
    graph that pauses for a sign-off has ended its run, so the wait isn't counted."""
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    began = monotonic()
    try:
        yield
    finally:
        seconds = monotonic() - began
        api.record_work_time(claim_id, thread_id, run_id, started_at, seconds)


def run(
    claim_id: str,
    thread_id: str,
    run_id: str | None,
    llm: BaseChatModel | None = None,
    checker: BaseChatModel | None = None,
) -> None:
    """Work the claim's graph on its thread, timing the work."""
    agent = graph(claim_id, thread_id, run_id, llm, checker)
    settings = harness.config(thread_id)
    with timed(claim_id, thread_id, run_id):
        go(agent, claim_id, settings)


def go(agent: harness.Agent, claim_id: str, settings: harness.RunnableConfig) -> None:
    """Start the graph, or carry on from its last saved step, up to its end or its
    pause. A pause a handler has answered resumes, even if they did so before it was
    saved."""
    began = api.get_claim(claim_id)
    saved = harness.saved(agent, settings)
    if not saved.values:
        harness.start(agent, request(began), settings)
    elif not saved.interrupts:
        harness.carry_on(agent, settings)
    given = answer(api.get_claim(claim_id), began)
    if given and harness.saved(agent, settings).interrupts:
        harness.resume(agent, given, settings)


def unfinished(
    claim: dict[str, Any], llm: BaseChatModel | None, checker: BaseChatModel | None
) -> bool:
    """Paid, by the agent or a sign-off, with its thread yet to finish."""
    if claim["paid_amount"] is None:
        return False
    claim_id, thread_id = claim["claim_id"], claim["thread_id"]
    agent = graph(claim_id, thread_id, None, llm, checker)
    return bool(harness.saved(agent, harness.config(thread_id)).next)


def work_claim(
    claim_id: str,
    run_id: str | None,
    llm: BaseChatModel | None = None,
    checker: BaseChatModel | None = None,
) -> str:
    """Work a claim in a run, or none, and say in one line how it ended.

    A waiting claim starts afresh on a new thread. A claim in progress, or approved
    and not yet paid, carries on with its own thread, as the same attempt. So does a
    claim that a handler sent back, once it's taken, which one caller can do. A claim
    that's paid only finishes its thread, such as after a sign-off. A failed attempt
    fails the claim, which goes back in the queue or, the second time, to a handler. A
    rate limit or a timeout from the model, Ctrl-C or a crash isn't caught: the claim
    stays in progress, to carry on from its last saved step. So does a claim whose run
    is stopped or cancelled, before its next model call.
    """
    claim = began = api.get_claim(claim_id)
    if claim["status"] == "sent_back":
        claim = api.take_claim(claim_id, resuming=False)
        if claim is None:
            return f"{outcome(api.get_claim(claim_id))}  ({BEING_WORKED})"
    if claim["status"] == "waiting":
        thread_id = str(uuid.uuid4())
        api.start_claim(claim_id, thread_id)
    elif (
        claim["status"] == "in_progress"
        or unpaid(claim)
        or unfinished(claim, llm, checker)
    ):
        thread_id = claim["thread_id"]
    else:
        return f"{outcome(claim)}  (already worked)"
    error = None
    try:
        run(claim_id, thread_id, run_id, llm, checker)
    except (ModelRateLimitError, ModelTimeoutError):
        raise
    except harness.Stopped:
        return f"{outcome(api.get_claim(claim_id))}  not finished: the run is stopped"
    except Exception as exc:
        error = harness.error_text(exc)
    claim = api.get_claim(claim_id)
    # Sent back since, so any work on it is now another's.
    ours = claim["sent_back"] == began["sent_back"]
    if ours and claim["status"] == "in_progress" and claim["decision"] is None:
        error = error or "The agent finished without a decision"
        claim = api.fail_claim(claim_id, thread_id, error)
        return f"{outcome(claim)}  {FAILED[claim['status']]}: {error}"
    return outcome(claim) + (f"  error: {error}" if error else "")
