"""Append-only session events and the storage ports (design.md 4.2)."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from taw.domain.messages import ModelRequest, ModelResponse

EventType = Literal[
    "run.started",
    "model.requested",
    "model.completed",
    "model.failed",
    "model.retrying",
    "model.switched",
    "tool.called",
    "tool.completed",
    "artifact.created",
    "context.compacted",
    "action.proposed",
    "approval.requested",
    "action.resolved",
    "memory.recalled",
    "memory.proposed",
    "skill.selected",
    "request.notes",  # written 2026-11-11..12 only; kept so those logs still load
    "skill.proposed",
    "answer.checked",
    "helpers.started",
    "helpers.finished",
    "model.routed",
    "model.escalated",
    "run.completed",
    "run.failed",
    "budget.exceeded",
    "enterprise.denied",
]


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_id: str
    sequence: int
    type: EventType
    payload: dict[str, Any]
    # Seconds since the epoch when it was written; 0 for events stored before M6.
    at: float = 0.0


ENDS: frozenset[EventType] = frozenset({"run.completed", "run.failed", "budget.exceeded"})


def latest_end(events: list[Event]) -> Event | None:
    """How the task ended; None while it has not, or once it was started again after that."""
    last = next((e for e in reversed(events) if e.type in ENDS or e.type == "run.started"), None)
    return last if last is not None and last.type in ENDS else None


def tools_called(events: list[Event]) -> tuple[str, ...]:
    """The names of the tools a task called, each once, in a fixed order."""
    return tuple(sorted({str(e.payload["name"]) for e in events if e.type == "tool.called"}))


class Artifact(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    task_id: str
    media_type: str
    content: str
    content_hash: str
    role: Literal["tool_result", "answer", "attachment"]


class EventStore(Protocol):
    def append(self, task_id: str, type_: EventType, payload: dict[str, Any]) -> Event: ...

    def events(self, task_id: str) -> list[Event]: ...


class ArtifactStore(Protocol):
    def save_artifact(
        self, task_id: str, content: str, *, media_type: str, role: str
    ) -> Artifact: ...

    def get_artifact(self, artifact_id: str) -> Artifact | None: ...


class ModelAdapter(Protocol):
    """Domain port for a model; vendor SDK types never cross it."""

    @property
    def model_id(self) -> str: ...

    @property
    def context_limit_tokens(self) -> int: ...

    def generate(self, request: ModelRequest) -> ModelResponse: ...
