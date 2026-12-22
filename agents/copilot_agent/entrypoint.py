"""The Copilot as an AgentCore app of its own. The app posts a payload to its
/invocations that names an operation, and its /ping says whether a turn is going.
`npm run dev` serves it on 127.0.0.1:8081, and on AgentCore Runtime, copilot.py
does. It asks for no key: everything it does carries the handler's sign-in, which our
app checks on every call.
"""

import threading
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from agents.copilot_agent import operations, ready

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload: Any) -> dict[str, Any]:
    """Take the turn a payload asks for and answer at once, or refuse it."""
    ready.get_ready()
    try:
        operation = operations.read(payload)
    except ValidationError as exc:
        raise HTTPException(400, whats_wrong(exc)) from exc
    if isinstance(operation, operations.Health):
        return {"healthy": True}
    try:
        work = operation.take()
    except operations.Refused as exc:
        return {"refused": str(exc)}
    start(operation.operation, work)
    return {"accepted": True}


def whats_wrong(exc: ValidationError) -> str:
    """Each thing wrong with a payload, after where it is, without its values, since a
    payload holds the handler's sign-in."""
    return "; ".join(
        ": ".join([*map(str, error["loc"]), error["msg"]]) for error in exc.errors()
    )


def start(name: str, work: operations.Work) -> None:
    """Start the turn on a thread of its own, as a task the ping counts until it ends,
    so its Runtime session lasts as long as the turn."""
    task = app.add_async_task(name)

    def run() -> None:
        try:
            work()
        except Exception:
            app.logger.exception("The Copilot's %s failed", name)
        finally:
            app.complete_async_task(task)

    threading.Thread(target=run, daemon=True).start()
