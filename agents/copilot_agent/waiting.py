"""Waiting for a dispatch or an evaluation the Copilot started, in code: it checks our
app every few seconds, through a read a handler may use, and never calls the model."""

from time import monotonic, sleep
from typing import Any

from agents.copilot_agent import api

EVERY = 5  # Seconds between checks.
AT_MOST = 15 * 60  # Seconds before the Copilot stops waiting.


def wait(sign_in: str, run_id: str) -> dict[str, Any]:
    """The run once it has finished or stopped, or as it stands after 15 minutes."""
    began = monotonic()
    while True:
        run = api.get_run(sign_in, run_id)
        if run["status"] != "running" or monotonic() - began >= AT_MOST:
            return run
        sleep(EVERY)


def name(run: dict[str, Any]) -> str:
    return f"{run['kind'].capitalize()} {run['number']}"


def where(run: dict[str, Any]) -> str:
    """Where on the dashboard a handler follows a run."""
    if run["kind"] == "dispatch":
        return "on the Queue page"
    return f"on its page under Evaluations, #/scoreboard/{run['run_id']}"


def unfinished(run: dict[str, Any]) -> str | None:
    """Why a run has no results yet, if it hasn't finished."""
    if run["status"] == "running":
        return f"{name(run)} is still going after 15 minutes. Follow it {where(run)}."
    if run["status"] == "stopped":
        return f"{name(run)} stopped: {run['stopped_because']}"
    return None
