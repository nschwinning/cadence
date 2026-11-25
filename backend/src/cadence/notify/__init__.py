"""Push-notification abstraction.

The rest of the app depends only on the :class:`Notifier` protocol; concrete
delivery lives in :class:`PushoverNotifier`, and :class:`NullNotifier` is a no-op.
:func:`cadence.credentials.resolver.notifier_for` selects between them from a
user's (or the platform's) stored Pushover keys.
"""

from __future__ import annotations

from cadence.notify.base import Notifier
from cadence.notify.null import NullNotifier
from cadence.notify.pushover import PushoverNotifier

__all__ = [
    "Notifier",
    "NullNotifier",
    "PushoverNotifier",
]
