"""Lets a user cancel a reply that is still being generated."""

from contextvars import ContextVar
from threading import Event
from typing import Optional

# Set while a reply is generated, see memory.track_generation.
CURRENT_STOP: ContextVar[Optional[Event]] = ContextVar("current_stop", default=None)


def is_cancelled() -> bool:
    """
    Check if the reply generated in the current context was cancelled.

    Returns:
        bool: True if it was cancelled, False otherwise or outside of a reply.
    """
    stop = CURRENT_STOP.get()
    return stop is not None and stop.is_set()
