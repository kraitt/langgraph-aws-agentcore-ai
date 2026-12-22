"""Getting ready, on the first request the agent gets. Nothing happens before it, since
on Runtime every session starts from one snapshot of the process, and would share
whatever the process had already opened.
"""

import os
import random
import threading
from functools import cache

from agents.claims_agent import harness

# Set by the deployment, never on a laptop: `agentcore dev` gives the local agent the
# settings in agentcore/agentcore.json, so the sign isn't there.
ON_RUNTIME = "UNDERCOVER_ON_RUNTIME"
NO_CLIENT = "UNDERCOVER_AGENT_CLIENT_ID is missing. Add it to .env."
lock = threading.Lock()


def on_runtime() -> bool:
    """Whether the agent is on Runtime, where AWS has already checked who may invoke
    it."""
    return os.getenv(ON_RUNTIME) == "true"


def get_ready() -> None:
    """Get ready, once for the process. If it fails, the next request tries again."""
    with lock:
        prepare()


@cache
def prepare() -> None:
    if on_runtime():
        random.seed()
    if not os.getenv("UNDERCOVER_AGENT_CLIENT_ID"):
        raise RuntimeError(NO_CLIENT)
    harness.checkpointer()  # Makes the process's one saver.
