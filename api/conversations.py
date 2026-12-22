"""The Copilot's conversations, each the signed-in handler's own, with their turns and
the steps of each turn as the sidebar shows them.

One turn goes at a time in a conversation. A turn works, may wait for the handler to
answer a confirmation, and ends done or failed. A turn still working 20 minutes after
it started, or after the handler answered it, shows as stopped, and the handler can
carry on. The Copilot records each step, pause and end here, with the handler's
sign-in, and only while its turn works.

A conversation names its turns in order, so every turn is read by its key. A new turn
is written with the conversation, conditioned on its revision, so two messages at once
give one turn. Every change to a turn, and every step recorded on it, is conditioned
on the turn's revision, so a late word from a turn that has stopped working can't
land.
"""

import uuid
from datetime import UTC, datetime, timedelta
from operator import itemgetter
from typing import Any

from boto3.dynamodb.conditions import Attr, Key
from fastapi import APIRouter, HTTPException

from api import copilot_service, going, store
from api.auth import SignedIn, SignedInWithToken
from api.models import (
    Confirmation,
    ConfirmationAnswer,
    Conversation,
    ConversationSummary,
    CopilotStep,
    FinishedCopilotStep,
    Handler,
    NewCopilotStep,
    NewMessage,
    StartedTurn,
    Turn,
    TurnEnd,
    TurnFailure,
)

STOPS_AFTER = timedelta(minutes=20)
STILL_WORKING = (
    "The Copilot is still working on your last message. Wait for its answer, then"
    " try again."
)
ANSWER_FIRST = "Answer the confirmation first."
NOTHING_WAITING = "There's no confirmation waiting."

type Item = dict[str, Any]

router = APIRouter()


def moment() -> str:
    """The time now, to the millisecond, since a step can take less than a second."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def since(start: str) -> float:
    """The seconds from a time the records keep until now."""
    return (datetime.now(UTC) - datetime.fromisoformat(start)).total_seconds()


def stretch_start(turn: Item) -> str:
    """When the turn's current stretch of work began: its start, or the handler's
    latest answer."""
    return turn.get("answered_at") or turn["started_at"]


def shown_status(turn: Item) -> str:
    """A turn's status, or stopped for one still working 20 minutes after its current
    stretch of work began. A turn that waits for the handler is never stopped."""
    late = since(stretch_start(turn)) >= STOPS_AFTER.total_seconds()
    return "stopped" if turn["status"] == "working" and late else turn["status"]


def find_conversation(handler: Handler, conversation_id: str) -> Item:
    """The handler's own conversation, or a 404, so nobody else can see that it's
    there."""
    found = store.get("conversations", conversation_id=conversation_id)
    if found is None or found["handler_id"] != handler.handler_id:
        raise HTTPException(404, f"Conversation {conversation_id} not found")
    return found


def latest_turn(conversation: Item) -> Item:
    return store.found("turns", "Turn", turn_id=conversation["turn_ids"][-1])


def working_turn(
    handler: Handler, conversation_id: str, turn_id: str
) -> tuple[Item, Item]:
    """The handler's conversation and one of its turns, or a 409 when the turn isn't
    working, so a late word from a turn can't change it."""
    conversation = find_conversation(handler, conversation_id)
    turn = store.get("turns", turn_id=turn_id)
    if turn is None or turn["conversation_id"] != conversation_id:
        raise HTTPException(404, f"Turn {turn_id} not found")
    status = shown_status(turn)
    if status != "working":
        raise HTTPException(409, f"Turn {turn['number']} isn't working: it's {status}.")
    return conversation, turn


def as_step(item: Item, turn_status: str) -> CopilotStep:
    stopped = item["state"] == "working" and turn_status != "working"
    state = "stopped" if stopped else item["state"]
    return CopilotStep.model_validate(
        store.filled({**item, "state": state}, CopilotStep.model_fields)
    )


def as_turn(turn: Item, steps: list[Item]) -> Turn:
    """A turn with its steps in order."""
    status = shown_status(turn)
    shown = {**turn, "status": status, "steps": [as_step(s, status) for s in steps]}
    return Turn.model_validate(store.filled(shown, Turn.model_fields))


def steps_of(conversation_id: str) -> list[Item]:
    """The conversation's steps in order."""
    return store.query("copilot_steps", Key("conversation_id").eq(conversation_id))


def as_turns(conversation: Item) -> list[Turn]:
    """The conversation's turns in order, each with its steps in order."""
    steps: dict[str, list[Item]] = {}
    for step in steps_of(conversation["conversation_id"]):
        steps.setdefault(step["turn_id"], []).append(step)
    keys = [{"turn_id": turn_id} for turn_id in conversation["turn_ids"]]
    found = sorted(store.get_many("turns", keys), key=itemgetter("number"))
    return [as_turn(turn, steps.get(turn["turn_id"], [])) for turn in found]


def turn_now(conversation_id: str, turn_id: str) -> Turn:
    """A turn as it now is, with its steps."""
    turn = store.found("turns", "Turn", turn_id=turn_id)
    steps = [step for step in steps_of(conversation_id) if step["turn_id"] == turn_id]
    return as_turn(turn, steps)


def new_turn(conversation_id: str, number: int, message: str, at: str) -> Item:
    """A new turn, working."""
    return {
        "turn_id": str(uuid.uuid4()),
        "conversation_id": conversation_id,
        "number": number,
        "message": message,
        "status": "working",
        "seconds": 0.0,
        "started_at": at,
        "revision": 0,
    }


def touched(conversation: Item, at: str) -> Item:
    return store.revised("conversations", {**conversation, "updated_at": at})


def changed(turn: Item, **values: Any) -> Item:
    """A turn's change for a transaction; a value of None leaves the field out."""
    return store.revised("turns", {**turn, **values})


def worked(turn: Item, until: str) -> float:
    """The turn's seconds of work, with the current stretch to a time."""
    start = datetime.fromisoformat(stretch_start(turn))
    return turn["seconds"] + (datetime.fromisoformat(until) - start).total_seconds()


def end(conversation: Item, turn: Item, status: str, **values: Any) -> None:
    ended_at = moment()
    store.transact(
        changed(
            turn,
            status=status,
            ended_at=ended_at,
            seconds=worked(turn, ended_at),
            **values,
        ),
        touched(conversation, ended_at),
    )


def fail(turn_id: str, error: str) -> None:
    """Fail a turn that's still working, with what went wrong."""

    def failing() -> None:
        turn = store.found("turns", "Turn", turn_id=turn_id)
        if turn["status"] == "working":
            conversation_id = turn["conversation_id"]
            conversation = store.found(
                "conversations", "Conversation", conversation_id=conversation_id
            )
            end(conversation, turn, "failed", error=error)

    store.retrying(failing)


def back_to_waiting(turn_id: str) -> None:
    """Put back a confirmation the Copilot didn't take, for the handler to answer."""

    def going_back() -> None:
        turn = store.found("turns", "Turn", turn_id=turn_id)
        if turn["status"] == "working":
            store.transact(
                changed(turn, status="waiting", answer_given=None, answered_at=None)
            )

    store.retrying(going_back)


def pause(conversation: Item, turn: Item, card: Confirmation, *others: Item) -> Turn:
    """Make a working turn wait for the handler's answer to a confirmation card."""
    paused_at = moment()
    store.transact(
        changed(
            turn,
            status="waiting",
            card=card.model_dump(),
            answer_given=None,
            paused_at=paused_at,
            seconds=worked(turn, paused_at),
        ),
        touched(conversation, paused_at),
        *others,
    )
    return turn_now(turn["conversation_id"], turn["turn_id"])


def take_turn(
    conversation_id: str, turn_id: str, message: str, sign_in: str
) -> StartedTurn:
    """Hand a new turn to the Copilot. A turn it didn't take fails with the reason."""
    with going.not_taken(lambda why: fail(turn_id, why)):
        copilot_service.take_turn(conversation_id, turn_id, message, sign_in)
    return StartedTurn(conversation_id=conversation_id, turn_id=turn_id)


@router.get("/api/conversations", operation_id="list_conversations")
def list_conversations(handler: SignedIn) -> list[ConversationSummary]:
    """List the signed-in handler's conversations, newest first."""
    found = store.query(
        "conversations",
        Key("handler_id").eq(handler.handler_id),
        index="by_handler",
        forward=False,
    )
    return [ConversationSummary.model_validate(item) for item in found]


@router.post("/api/conversations", operation_id="start_conversation", status_code=202)
def start_conversation(body: NewMessage, signed: SignedInWithToken) -> StartedTurn:
    """Start a conversation with the Copilot on a first message."""
    conversation_id = str(uuid.uuid4())
    created_at = moment()
    turn = new_turn(conversation_id, 1, body.message, created_at)
    conversation = {
        "conversation_id": conversation_id,
        "handler_id": signed.handler.handler_id,
        "title": body.message,
        "created_at": created_at,
        "updated_at": created_at,
        "turn_ids": [turn["turn_id"]],
        "revision": 0,
    }
    store.transact(
        store.write("conversations", conversation), store.write("turns", turn)
    )
    return take_turn(conversation_id, turn["turn_id"], body.message, signed.token)


@router.get("/api/conversations/{conversation_id}", operation_id="get_conversation")
def get_conversation(conversation_id: str, handler: SignedIn) -> Conversation:
    """Get a conversation, with each turn's steps, status, card and answer."""
    conversation = find_conversation(handler, conversation_id)
    return Conversation.model_validate(
        {**conversation, "turns": as_turns(conversation)}
    )


@router.post(
    "/api/conversations/{conversation_id}/messages",
    operation_id="send_message",
    status_code=202,
)
def send_message(
    conversation_id: str, body: NewMessage, signed: SignedInWithToken
) -> StartedTurn:
    """Send the Copilot a message, once it has finished with the last one."""

    def adding() -> str:
        conversation = find_conversation(signed.handler, conversation_id)
        latest = latest_turn(conversation)
        status = shown_status(latest)
        if status == "working":
            raise HTTPException(409, STILL_WORKING)
        if status == "waiting":
            raise HTTPException(409, ANSWER_FIRST)
        started_at = moment()
        turn = new_turn(conversation_id, latest["number"] + 1, body.message, started_at)
        turn_ids = [*conversation["turn_ids"], turn["turn_id"]]
        store.transact(
            store.revised(
                "conversations",
                {**conversation, "turn_ids": turn_ids, "updated_at": started_at},
            ),
            store.write("turns", turn),
        )
        return turn["turn_id"]

    turn_id = store.retrying(adding)
    return take_turn(conversation_id, turn_id, body.message, signed.token)


@router.post(
    "/api/conversations/{conversation_id}/confirmation",
    operation_id="answer_confirmation",
    status_code=202,
)
def answer_confirmation(
    conversation_id: str, body: ConfirmationAnswer, signed: SignedInWithToken
) -> StartedTurn:
    """Answer the confirmation a turn waits on: sign_off or cancel."""

    def answering() -> str:
        turn = latest_turn(find_conversation(signed.handler, conversation_id))
        if turn["status"] != "waiting":
            raise HTTPException(409, NOTHING_WAITING)
        store.transact(
            changed(
                turn, status="working", answer_given=body.answer, answered_at=moment()
            )
        )
        return turn["turn_id"]

    turn_id = store.retrying(answering)
    with going.not_taken(lambda _: back_to_waiting(turn_id)):
        copilot_service.answer_confirmation(
            conversation_id, turn_id, body.answer, signed.token
        )
    return StartedTurn(conversation_id=conversation_id, turn_id=turn_id)


# What the Copilot records as it works a turn, as the handler whose turn it is


@router.post(
    "/api/conversations/{conversation_id}/steps", operation_id="add_copilot_step"
)
def add_copilot_step(
    conversation_id: str, body: NewCopilotStep, handler: SignedIn
) -> CopilotStep:
    """Record a step the Copilot has started on a working turn."""

    def adding() -> Item:
        _, turn = working_turn(handler, conversation_id, body.turn_id)
        step = {
            "conversation_id": conversation_id,
            "step_id": store.number("copilot_steps"),
            "state": "working",
            "sources": [],
            "started_at": moment(),
            **body.model_dump(),
        }
        store.transact(
            store.write("copilot_steps", step), store.unchanged("turns", turn)
        )
        return step

    return as_step(store.retrying(adding), "working")


@router.put(
    "/api/conversations/{conversation_id}/steps/{step_id}",
    operation_id="finish_copilot_step",
)
def finish_copilot_step(
    conversation_id: str, step_id: int, body: FinishedCopilotStep, handler: SignedIn
) -> CopilotStep:
    """Record how a step ended: done, refused or failed, with what came back."""

    def finishing() -> Item:
        step = store.get(
            "copilot_steps", conversation_id=conversation_id, step_id=step_id
        )
        if step is None:
            raise HTTPException(404, f"Step {step_id} not found")
        _, turn = working_turn(handler, conversation_id, step["turn_id"])
        if step["state"] != "working":
            raise HTTPException(409, f"Step {step_id} is {step['state']}")
        finished = {**step, "seconds": since(step["started_at"]), **body.model_dump()}
        store.transact(
            store.write("copilot_steps", finished, Attr("state").eq("working")),
            store.unchanged("turns", turn),
        )
        return finished

    return as_step(store.retrying(finishing), "working")


@router.post(
    "/api/conversations/{conversation_id}/turns/{turn_id}/end",
    operation_id="end_turn",
)
def end_turn(
    conversation_id: str, turn_id: str, body: TurnEnd, handler: SignedIn
) -> Turn:
    """End a working turn with the Copilot's answer, its model calls and their cost."""

    def ending() -> None:
        conversation, turn = working_turn(handler, conversation_id, turn_id)
        end(conversation, turn, "done", **body.model_dump())

    store.retrying(ending)
    return turn_now(conversation_id, turn_id)


@router.post(
    "/api/conversations/{conversation_id}/turns/{turn_id}/failure",
    operation_id="fail_turn",
)
def fail_turn(
    conversation_id: str, turn_id: str, body: TurnFailure, handler: SignedIn
) -> Turn:
    """Fail a working turn, with what went wrong."""

    def failing() -> None:
        conversation, turn = working_turn(handler, conversation_id, turn_id)
        end(conversation, turn, "failed", error=body.error)

    store.retrying(failing)
    return turn_now(conversation_id, turn_id)
