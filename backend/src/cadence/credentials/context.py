"""The key set an AI run works with (its agents, web searches and news fetches).

Agent runs go through the openai-agents SDK, whose tools and model calls offer no seam
to pass keys explicitly, so the key set travels in a context variable set around the
run. Only the AI layer reads it; brokers and notifiers get their keys explicitly.
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cadence.credentials.service import KeySet

_run_keys: contextvars.ContextVar[KeySet | None] = contextvars.ContextVar(
    "cadence_run_keys", default=None
)


@contextlib.contextmanager
def run_keys(keys: KeySet) -> Iterator[KeySet]:
    """Make ``keys`` the key set of everything run inside the block."""
    token = _run_keys.set(keys)
    try:
        yield keys
    finally:
        _run_keys.reset(token)


def current_run_keys() -> KeySet | None:
    """The key set of the surrounding :func:`run_keys` block, or ``None``."""
    return _run_keys.get()
