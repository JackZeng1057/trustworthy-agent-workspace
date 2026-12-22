"""A task's helpers as the page draws them: one card each, live (design.md 5.27).

Built from events alone: the parent's `helpers.started` / `helpers.finished` say who was sent
and how it ended; each helper is a task of its own, so what it is doing now is the latest step
in its own log. `HelperWatch` reads only events it has not seen, so the live feed can ask for
the view several times a second.
"""

from __future__ import annotations

from typing import Any, Protocol

from taw.chat_view import step
from taw.domain.budget import uncached
from taw.domain.events import Event

ENDS = {"run.completed": "completed", "run.failed": "failed", "budget.exceeded": "failed"}


class _Events(Protocol):
    def events(self, task_id: str, after: int = 0) -> list[Event]: ...


class _Helper:
    """One helper: what it was sent for, and what its own log says so far."""

    def __init__(self, sent: dict[str, Any], round_: int) -> None:
        self.task_id = str(sent["task_id"])
        self.last = 0
        self.began = self.latest = 0.0
        self.shown: dict[str, Any] = {
            "task_id": self.task_id,
            "round": round_,
            "title": sent.get("title") or sent["id"],
            "task": sent.get("task", ""),
            "status": "running",
            "step": "",
            "steps": 0,
            "tokens": 0,
            "error": "",
        }

    @property
    def over(self) -> bool:
        return bool(self.shown["status"] != "running")

    def read(self, store: _Events) -> None:
        for event in store.events(self.task_id, self.last):
            self.last, self.latest = event.sequence, event.at
            self.began = self.began or event.at
            found = step(event)
            if found and found[0] != "phase":
                self.shown["step"] = found[1]
                self.shown["steps"] += 1
            if event.type == "model.completed":
                usage = event.payload.get("usage", {})
                read = int(usage.get("input_tokens", 0)) - int(usage.get("cached_input_tokens", 0))
                self.shown["tokens"] += max(0, read) + int(usage.get("output_tokens", 0))
            if event.type in ENDS:
                self._ended(ENDS[event.type], event.payload)

    def _ended(self, status: str, payload: dict[str, Any]) -> None:
        self.shown |= {"status": status, "error": str(payload.get("error", ""))[:300]}
        if counters := payload.get("counters"):
            self.shown["tokens"] = uncached(counters) + counters["output_tokens"]

    def settle(self, result: dict[str, Any]) -> None:
        """The run's own verdict wins: one that answered past its share or time failed."""
        self.shown |= {"status": result["status"], "error": result.get("error", "")}


class HelperWatch:
    def __init__(self, store: _Events, events: list[Event]) -> None:
        self._store = store
        self._helpers: dict[str, _Helper] = {}
        self._rounds = self._seen = 0
        self.add(events)

    def add(self, events: list[Event]) -> None:
        """More of the parent's events; ones already seen are skipped."""
        for event in events:
            if event.sequence <= self._seen:
                continue
            self._seen = event.sequence
            if event.type == "helpers.started":
                self._rounds += 1
                for sent in event.payload["helpers"]:
                    self._helpers[str(sent["task_id"])] = _Helper(sent, self._rounds)
            elif event.type == "helpers.finished":
                for result in event.payload["helpers"]:
                    if helper := self._helpers.get(str(result.get("task_id"))):
                        helper.read(self._store)
                        helper.settle(result)

    def view(self, *, running: bool) -> list[dict[str, Any]]:
        """Every helper in the order sent; `running`: whether the parent still is."""
        shown = []
        for helper in self._helpers.values():
            if not helper.over:
                helper.read(self._store)
            status = helper.shown["status"]
            if status == "running" and not running:  # the parent was cut off under it
                status = "interrupted"
            seconds = round(max(0.0, helper.latest - helper.began), 1)
            began = helper.began
            shown.append({**helper.shown, "status": status, "began": began, "seconds": seconds})
        return shown
