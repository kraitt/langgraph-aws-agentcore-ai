"""Getting the Copilot ready, on its first request. Nothing happens before it, since on
Runtime every session starts from one snapshot of the process, and would share whatever
the process had already fetched or opened. The Copilot needs no key: everything it does
carries the handler's sign-in, and its model is on Bedrock, with the runtime's own role.
"""

import os
import random
import threading
from functools import cache

from agents.copilot_agent import harness

ON_RUNTIME = "UNDERCOVER_ON_RUNTIME"  # Set by the deployment, never on a laptop.
lock = threading.Lock()


def on_runtime() -> bool:
    """Whether the Copilot is on Runtime."""
    return os.getenv(ON_RUNTIME) == "true"


def get_ready() -> None:
    """Get ready, once for the process. If it fails, the next request tries again."""
    with lock:
        prepare()


@cache
def prepare() -> None:
    if on_runtime():
        random.seed()
    harness.checkpointer()  # Makes the process's one saver.
