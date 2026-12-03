"""Memory tools: propose a note for the person's review, and look notes up (design.md 5.7).

Proposing changes nothing a task can see; only the person's approval does. There
is no tool to approve, edit or revoke a memory.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.memory import (
    MAX_CONTENT_CHARS,
    MAX_SOURCE_CHARS,
    WORKSPACE_PREFIX,
    Memory,
    MemoryDraft,
    MemoryKind,
    MemoryRefused,
    is_personal,
)
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

PROPOSE_MEMORY = "propose_memory"
RECALL_MEMORY = "recall_memory"
PROPOSER = "agent"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProposeInput(_Strict):
    kind: MemoryKind = Field(
        description="procedural: how the user wants things done; semantic: a fact; "
        "episodic: what happened"
    )
    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS, description="One note")
    source: str = Field(
        min_length=1, max_length=MAX_SOURCE_CHARS, description="File and line, or 'user said'"
    )
    scope: Literal["workspace", "user"] = Field(
        default="workspace", description="user: applies in every workspace"
    )
    replaces: str | None = Field(default=None, description="Id of the note this corrects")


class RecallInput(_Strict):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=8)


def _scope(context: ToolContext, wanted: str) -> str:
    """The workspace's scope, or the task creator's own (one per person with enterprise on)."""
    workspace = next((s for s in context.scopes if s.startswith(WORKSPACE_PREFIX)), None)
    own = next((s for s in context.scopes if is_personal(s)), None)
    chosen = workspace if wanted == "workspace" and workspace else own
    if chosen is None:
        raise ToolFailure("This task cannot keep personal notes")
    return chosen


def _full_id(context: ToolContext, short: str | None) -> str | None:
    """The model sees 8-character ids; find the one it means."""
    if short is None or context.memory is None:
        return None
    matches = [m.id for m in context.memory.memories(context.scopes) if m.id.startswith(short)]
    if len(matches) != 1:
        raise ToolFailure(f"No single note has the id {short}")
    return matches[0]


def _propose(args: ProposeInput, context: ToolContext) -> Any:
    if context.memory is None:
        raise ToolFailure("This task has no memory")
    draft = MemoryDraft(
        kind=args.kind,
        scope=_scope(context, args.scope),
        content=args.content,
        source=args.source,
        supersedes=_full_id(context, args.replaces),
        task_id=context.task_id,
    )
    try:
        proposal = context.memory.propose(draft, PROPOSER)
    except MemoryRefused as error:
        raise ToolFailure(str(error)) from error
    note = "Filed for the user's review. It is not in effect until they approve."
    return {
        "proposal_id": proposal.id,
        "status": proposal.status,
        "kind": args.kind,
        "content": proposal.draft.content,
        "note": note,
    }


def _view(memory: Memory) -> dict[str, Any]:
    return {
        "id": memory.id[:8],
        "kind": memory.kind,
        "content": memory.content,
        "source": memory.source,
    }


def _recall(args: RecallInput, context: ToolContext) -> Any:
    if context.memory is None:
        raise ToolFailure("This task has no memory")
    found = context.memory.search(context.scopes, args.query, args.top_k)
    return {
        "notes": [_view(m) for m in found],
        "note": "Approved earlier and possibly outdated; files win over them.",
    }


_PROPOSE = (
    "Suggest a short note to keep for future tasks, when the user states a lasting preference "
    "or you learn something costly to rediscover. The user reviews it; it is not in effect yet."
)
_RECALL = "Look up notes the user approved earlier (facts and past events) by topic."


def register_memory_tools(catalog: ToolCatalog) -> None:
    catalog.register(
        RegisteredTool(
            ToolManifest(
                name=PROPOSE_MEMORY,
                description=_PROPOSE,
                side_effect="local_write",
                idempotent=False,
            ),
            ProposeInput,
            _propose,
        )
    )
    catalog.register(
        RegisteredTool(ToolManifest(name=RECALL_MEMORY, description=_RECALL), RecallInput, _recall)
    )
