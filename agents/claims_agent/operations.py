"""The operations the agent takes, each as the payload that asks for it. Taking one
checks what it must and returns its work, or raises Refused with the reason.

The app records what's to be worked, and keeps one run or round going at a time, so the
agent is handed an id. Its work tells the app each minute that it's still going, and
work that fails stops its own run or round alone.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from agents.claims_agent import api, claim_agent, dispatcher, harness, improver
from agents.claims_agent.heartbeat import telling

type Work = Callable[[], object]


class Refused(Exception):
    """The agent won't take the work, and why."""


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Health(Payload):
    """Check that the agent is ready."""

    operation: Literal["health"]


class ResumeClaim(Payload):
    """Resume a paused claim, once a handler has answered it."""

    operation: Literal["resume_claim"]
    claim_id: str

    def take(self) -> Work:
        reason = claim_agent.take_to_resume(self.claim_id)
        if reason:
            raise Refused(reason)
        return self.work

    def work(self) -> None:
        """Work the claim, holding it by telling the app each minute."""
        with telling(lambda: api.hear_from_claim(self.claim_id)):
            print(claim_agent.work_claim(self.claim_id, None), flush=True)


class WorkRun(Payload):
    """Work a dispatch or an evaluation."""

    operation: Literal["work_run"]
    run_id: str

    def take(self) -> Work:
        status = api.get_run(self.run_id)["status"]
        if status != "running":
            raise Refused(f"Run {self.run_id} is {status}.")
        return self.work

    def work(self) -> None:
        try:
            with telling(lambda: api.hear_from_run(self.run_id)):
                dispatcher.work(self.run_id)
        except Exception as exc:
            api.stop_run(self.run_id, harness.error_text(exc))
            raise


class RoundPayload(Payload):
    round_id: str

    def take_round(self, proposal_id: str | None, work: Work) -> Work:
        """Take work on an open round, which the round's failure stops."""
        reason = improver.why_not(self.round_id, proposal_id)
        if reason:
            raise Refused(reason)

        def until_done() -> None:
            try:
                with telling(lambda: improver.keep_going(self.round_id)):
                    work()
            except Exception as exc:
                improver.fail(self.round_id, harness.error_text(exc))
                raise

        return until_done


class WorkRound(RoundPayload):
    """Work a new round of improvement."""

    operation: Literal["work_round"]

    def take(self) -> Work:
        return self.take_round(None, lambda: improver.start(self.round_id))


class CarryRoundOn(RoundPayload):
    """Carry a round on after a handler's review of a proposal."""

    operation: Literal["carry_round_on"]
    proposal_id: str

    def take(self) -> Work:
        return self.take_round(
            self.proposal_id,
            lambda: improver.carry_on(self.round_id, self.proposal_id),
        )


type Operation = Annotated[
    Health | ResumeClaim | WorkRun | WorkRound | CarryRoundOn,
    Field(discriminator="operation"),
]
PAYLOADS: TypeAdapter[Operation] = TypeAdapter(Operation)


def read(payload: Any) -> Operation:
    """The operation a payload asks for, or pydantic's ValidationError."""
    return PAYLOADS.validate_python(payload)
