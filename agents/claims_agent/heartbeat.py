"""Telling the app, while a piece of work goes on, that it's still going."""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

log = logging.getLogger(__name__)


@contextmanager
def telling(tell: Callable[[], object], every: float = 60) -> Iterator[None]:
    """Call tell each minute, on a thread of its own, until the work inside is done. A
    call that fails is only logged."""
    done = threading.Event()

    def keep_telling() -> None:
        while not done.wait(every):
            try:
                tell()
            except Exception as exc:
                log.warning("Telling the app that the work goes on failed: %s", exc)

    teller = threading.Thread(target=keep_telling, daemon=True)
    teller.start()
    try:
        yield
    finally:
        done.set()
        teller.join()
