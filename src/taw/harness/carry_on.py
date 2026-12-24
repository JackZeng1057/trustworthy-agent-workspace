"""Whether a task a provider failure ended can carry on from there (design.md 9.84).

A lost network, a busy provider, an empty balance or a refused key ends the run, yet nothing
of the task is spoiled: the failed call left no message behind. The hint told the person to
continue from where it stopped, but the graph had already reached its end, so a resume
returned the same failure again and did nothing.
"""

from __future__ import annotations

from typing import Protocol

from taw.domain.events import Event, EventType

# Failures that pass or that the person can put right. A model that does not exist or a
# refused request would only fail the same way again.
PASSING = frozenset({"network", "busy", "credit", "auth"})
_CALLS: frozenset[EventType] = frozenset(
    {"run.started", "model.requested", "model.completed", "model.failed"}
)


class _Events(Protocol):
    def last_event(
        self, task_id: str, types: frozenset[EventType] | None = None
    ) -> Event | None: ...


def can_carry_on(store: _Events, task_id: str) -> bool:
    """True when the run's last word was a model call that failed for a passing reason."""
    last = store.last_event(task_id, _CALLS)
    return last is not None and last.type == "model.failed" and last.payload.get("kind") in PASSING
