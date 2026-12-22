"""The agent as an AgentCore app. The app posts a payload to its /invocations that names
an operation, and its /ping says whether work is going. `npm run dev` serves it on port
8080, and on AgentCore Runtime, main.py does.
"""

import threading
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp, RequestContext
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from agents.claims_agent import api, operations, ready

OUR_APP = "Only our app may ask the agent for work, with a handler's sign-in."

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload: Any, context: RequestContext) -> dict[str, Any]:
    """Take the work a payload asks for and answer at once, or refuse it."""
    ready.get_ready()
    check_caller(payload, context)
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


def check_caller(payload: Any, context: RequestContext) -> None:
    """Refuse a request without a handler's token, apart from the health check. The app
    says whose it is. On Runtime, AWS has already checked that the caller may invoke
    the agent."""
    health = isinstance(payload, dict) and payload.get("operation") == "health"
    if health or ready.on_runtime():
        return
    given = (context.request_headers or {}).get("Authorization", "")
    scheme, _, sign_in = given.partition(" ")
    if scheme.lower() != "bearer" or not sign_in or not api.is_handler(sign_in):
        raise HTTPException(401, OUR_APP)


def whats_wrong(exc: ValidationError) -> str:
    """Each thing wrong with a payload, after where it is."""
    return "; ".join(
        ": ".join([*map(str, error["loc"]), error["msg"]]) for error in exc.errors()
    )


def start(name: str, work: operations.Work) -> None:
    """Start work on a thread of its own, as a task the ping counts until it ends."""
    task = app.add_async_task(name)

    def run() -> None:
        try:
            work()
        except Exception:
            app.logger.exception("The work of %s failed", name)
        finally:
            app.complete_async_task(task)

    threading.Thread(target=run, daemon=True).start()
