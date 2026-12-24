"""Tools that propose a file change; nothing is written by calling them (design.md 5.6).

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
    proposal = Proposal(
        workspace_root=str(context.workspace.root),
        path=path,
        content=content,
        autonomy=context.autonomy,
        task_id=context.task_id,
    )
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


def changed_span(before: str | None, after: str) -> dict[str, Any]:
    """Where the applied change sits in `after` (design.md 9.40): its first and last line.

    Told to the model once a change is applied. It wrote the text itself, so the line
    numbers are what it lacks for citations; echoing the text back (about 540 tokens an
    edit) cost more uncached input than it saved. A pure removal points at the line
    before the gap (or line 1)."""
    old, new = (before or "").splitlines(), after.splitlines()
    same = min(len(old), len(new))
    head = next((i for i in range(same) if old[i] != new[i]), same)
    tail = 0
    while tail < same - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    end = len(new) - tail
    start = head + 1 if end > head else max(1, min(head, len(new)))
    return {"start_line": start, "end_line": max(start, end), "total_lines": len(new)}


def _write(args: WriteInput, context: ToolContext) -> Any:
    return _propose(context, args.path, args.content)


# A new file named like a throwaway reproduction (design.md 9.44: 3 of 25 SWE-bench tasks
# put test_repro.py into the repository instead of run_tests' scratch_files).
_THROWAWAY = ("test_repro", "repro", "reproduce", "scratch")
SCRATCH_NOTE = (
    "A test only for reproducing a bug or checking a fix goes to run_tests' scratch_files: "
    "it stays out of the person's repository and needs no approval."
)


def throwaway(record: ActionRecord) -> bool:
    """A new file whose name says it is a one-off reproduction or scratch test."""
    name = record.action.path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return record.action.operation == "create" and (name.startswith(_THROWAWAY) or "_repro" in name)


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
    "Propose creating a text file or replacing a whole one. Only a new plain document may "
    "apply at once (execute_safe); anything else waits for the user. An applied write can "
    "be rolled back; the result gives the outcome."
)
# Only where run_tests exists: named without it, models called a tool they did not have.
_WRITE_WITH_TESTS = " A test you only need for one run goes to run_tests' scratch_files, not here."
_EDIT = (
    "Propose replacing one exact passage of an existing file (cheaper than rewriting it). "
    "Same approval as propose_file_write."
)


def register_action_tools(catalog: ToolCatalog, *, tests: bool = False) -> None:
    """`tests`: whether `run_tests` is offered too, for one-off test files."""
    write = _WRITE + (_WRITE_WITH_TESTS if tests else "")
    for name, description, input_model, handler in (
        (PROPOSE_WRITE, write, WriteInput, _write),
        (PROPOSE_EDIT, _EDIT, EditInput, _edit),
    ):
        manifest = ToolManifest(
            name=name, description=description, side_effect="local_write", idempotent=False
        )
        catalog.register(RegisteredTool(manifest, input_model, handler))
