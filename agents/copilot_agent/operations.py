"""The operations the Copilot takes, each as the payload that asks for it. Taking a turn
asks our app who the sign-in belongs to, and checks that the conversation is theirs and
the turn is working, before any call to the model. It returns the turn's work, or
raises Refused with the reason.

The app records each turn before it hands it on, and keeps one turn going at a time in
a conversation, so the Copilot is handed the ids and the handler's sign-in, which is
never saved.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from agents.copilot_agent import harness, turns
from agents.copilot_agent.tools import SignIn

type Work = Callable[[], object]


class Refused(Exception):
    """The Copilot won't take the turn, and why."""


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Health(Payload):
    """Check that the Copilot is ready."""

    operation: Literal["health"]


class Turn(Payload):
    conversation_id: str
    turn_id: str
    sign_in: str = Field(repr=False)

    def signed(self) -> SignIn:
        """The turn's sign-in, once our app has accepted it."""
        try:
            return turns.check(self.sign_in, self.conversation_id, self.turn_id)
        except harness.Refused as refused:
            raise Refused(refused.reason) from refused


class TakeTurn(Turn):
    """Answer a handler's message."""

    operation: Literal["take_turn"]
    message: str

    def take(self) -> Work:
        signed = self.signed()
        return lambda: turns.take_turn(signed, self.message)


class AnswerConfirmation(Turn):
    """Carry a turn on with the handler's answer to the confirmation card."""

    operation: Literal["answer_confirmation"]
    answer: Literal["sign_off", "cancel"]

    def take(self) -> Work:
        signed = self.signed()
        return lambda: turns.answer_confirmation(signed, self.answer)


type Operation = Annotated[
    Health | TakeTurn | AnswerConfirmation, Field(discriminator="operation")
]
PAYLOADS: TypeAdapter[Operation] = TypeAdapter(Operation)


def read(payload: Any) -> Operation:
    """The operation a payload asks for, or pydantic's ValidationError."""
    return PAYLOADS.validate_python(payload)
