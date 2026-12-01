"""Answer text as it is generated, kept in memory only (design.md 5.9).

Deltas are for the screen: nothing here is stored, and the event log keeps only
the finished call. A hub holds the text of each task's current model call so a
listener can print pieces as they arrive and a late reader can catch up.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable

Listener = Callable[[str, str], None]
# Drafts of finished tasks stay briefly so a reader can pick up the last words; only
# this many tasks are kept, oldest dropped first.
MAX_DRAFTS = 200


class DeltaHub:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        # task id -> (model call number, text so far in that call)
        self._drafts: OrderedDict[str, tuple[int, str]] = OrderedDict()
        self._listeners: list[Listener] = []

    def listen(self, listener: Listener) -> Callable[[], None]:
        """Call `listener(task_id, text)` for every piece from now on; returns the unsubscribe."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def begin(self, task_id: str, call: int) -> None:
        """A new model call starts: its draft is empty."""
        with self._changed:
            self._drafts[task_id] = (call, "")
            self._drafts.move_to_end(task_id)
            while len(self._drafts) > MAX_DRAFTS:
                self._drafts.popitem(last=False)
            self._changed.notify_all()

    def push(self, task_id: str, text: str) -> None:
        if not text:
            return
        with self._changed:
            call, draft = self._drafts.get(task_id, (0, ""))
            self._drafts[task_id] = (call, draft + text)
            self._changed.notify_all()
        for listener in list(self._listeners):
            listener(task_id, text)

    def draft(self, task_id: str) -> tuple[int, str]:
        """(call number, text so far) of the task's current call; (0, "") when none."""
        with self._changed:
            return self._drafts.get(task_id, (0, ""))

    def wake(self) -> None:
        """Something a waiting reader cares about changed (a task ended)."""
        with self._changed:
            self._changed.notify_all()

    def wait(self, timeout: float) -> None:
        """Sleep until something changes or `timeout` passes."""
        with self._changed:
            self._changed.wait(timeout)
