"""Tools that propose a file change; nothing is written by calling them (agent.md 5.6).

The model can only propose. Approval, commit and rollback belong to the person
and the runtime, so no tool here (or anywhere) performs them.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw.actions.service import Proposal
from taw.domain.actions import MAX_TEXT_BYTES, ActionError, ActionRecord
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

PROPOSE_WRITE = "propose_file_write"
PROPOSE_EDIT = "propose_file_edit"
ACTION_TOOLS = (PROPOSE_WRITE, PROPOSE_EDIT)
# Still open: the run settles these after the tool round (harness/approval_step.py).
OPEN = frozenset({"proposed", "approved"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WriteInput(_Strict):
    path: str = Field(min_length=1, max_length=1_000, description="Relative to the workspace root")
    content: str = Field(max_length=MAX_TEXT_BYTES, description="The whole new file")


class EditInput(_Strict):
    path: str = Field(min_length=1, max_length=1_000, description="Relative to the workspace root")
    old_text: str = Field(min_length=1, description="Exact text, occurring once in the file")
    new_text: str


def _propose(context: ToolContext, path: str, content: str) -> dict[str, Any]:
    if context.actions is None or context.workspace is None:
        raise ToolFailure("This task cannot change files")
    proposal = Proposal(workspace_root=str(context.workspace.root), path=path, content=content,
                        autonomy=context.autonomy, task_id=context.task_id)  # fmt: skip
    try:
        record = context.actions.propose(proposal)
    except ActionError as error:
        raise ToolFailure(str(error)) from error
    if record.action.status not in OPEN:
        raise ToolFailure(
            f"This exact change was already {record.action.status}; do not propose it again."
        )
    return summary(record)


def summary(record: ActionRecord) -> dict[str, Any]:
    """What the model sees of an action: never its content, hash or nonce."""
    action = record.action
    return {
        "action_id": action.id,
        "path": action.path,
        "operation": action.operation,
        "status": action.status,
        "added_lines": action.added_lines,
        "removed_lines": action.removed_lines,
    }


EXCERPT_CONTEXT = 2
EXCERPT_LINES = 60


def changed_lines(before: str | None, after: str) -> dict[str, Any]:
    """The changed part of `after`, numbered, with a little context (agent.md 9.40).

    Shown to the model once a change is applied, so it need not read the file again
    to check its edit. One edit changes one contiguous span; a rewrite shows the span
    from the first to the last changed line, cut at EXCERPT_LINES."""
    old, new = (before or "").splitlines(), after.splitlines()
    same = min(len(old), len(new))
    head = next((i for i in range(same) if old[i] != new[i]), same)
    tail = 0
    while tail < same - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    start = max(1, head + 1 - EXCERPT_CONTEXT)
    end = min(len(new), max(len(new) - tail, head) + EXCERPT_CONTEXT)
    cut = end - start + 1 > EXCERPT_LINES
    end = start + EXCERPT_LINES - 1 if cut else end
    text = "\n".join(f"{n}| {new[n - 1]}" for n in range(start, end + 1))
    return {"start_line": start, "end_line": end, "total_lines": len(new), "text": text,
            **({"cut": True} if cut else {})}  # fmt: skip


def _write(args: WriteInput, context: ToolContext) -> Any:
    return _propose(context, args.path, args.content)


def _edit(args: EditInput, context: ToolContext) -> Any:
    if context.actions is None or context.workspace is None:
        raise ToolFailure("This task cannot change files")
    try:
        content = context.actions.edited(
            str(context.workspace.root), args.path, args.old_text, args.new_text
        )
    except ActionError as error:
        raise ToolFailure(str(error)) from error
    return _propose(context, args.path, content)


_WRITE = (
    "Propose creating a text file or replacing a whole one. Nothing is written until the "
    "user approves; the result gives the outcome."
)
_EDIT = (
    "Propose replacing one exact passage of an existing file (cheaper than rewriting it). "
    "Same approval as propose_file_write."
)


def register_action_tools(catalog: ToolCatalog) -> None:
    for name, description, input_model, handler in (
        (PROPOSE_WRITE, _WRITE, WriteInput, _write),
        (PROPOSE_EDIT, _EDIT, EditInput, _edit),
    ):
        manifest = ToolManifest(name=name, description=description, side_effect="local_write",
                                idempotent=False)  # fmt: skip
        catalog.register(RegisteredTool(manifest, input_model, handler))
