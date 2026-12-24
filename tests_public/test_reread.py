"""A read may be repeated once its file changed, and only then (design.md 9.87).

Seen in real runs on 2026-12-24: after an approved edit the model read the file again to
check it, and was told to use the result above, which was the text from before the edit.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from taw.domain.contract import make_contract
from taw.harness.graph import resume_task, run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer, call

Make = Callable[[ScriptedModel], Runtime]

NOTES = call("read_workspace_file", path="notes.md")
AGAIN = call("read_workspace_file", "again", path="notes.md")
EDIT = call("propose_file_edit", path="notes.md", old_text="180", new_text="90")


def _after_one_edit(rt: Runtime, workspace: Path, meanwhile: Callable[[], Any]) -> str:
    contract = make_contract(
        "Change 180 to 90 in notes.md", workspace_root=str(workspace), autonomy="propose"
    )
    waiting = run_contract(contract, rt.deps, rt.saver)
    assert waiting.status == "awaiting_approval"
    events = rt.deps.store.events(waiting.task_id)
    action = next(e.payload["action_id"] for e in events if e.type == "action.proposed")
    rt.actions.approve(rt.actions.challenge(action), rt.actor)
    meanwhile()
    return resume_task(waiting.task_id, rt.deps, rt.saver).status


def _last_result(model: ScriptedModel) -> str:
    return str(model.requests[-1].messages[-1]["content"])


def test_an_edited_file_is_read_again_and_shows_the_new_text(
    runtime: Make, workspace: Path
) -> None:
    model = ScriptedModel([NOTES, EDIT, AGAIN, answer("It says 90 now.")])
    assert _after_one_edit(runtime(model), workspace, lambda: None) == "completed"
    assert "Identical call" not in _last_result(model) and "90" in _last_result(model)


def test_a_file_someone_else_changed_can_be_read_again(runtime: Make, workspace: Path) -> None:
    """The model is told to: "the file changed after the proposal. Read it again"."""
    model = ScriptedModel([NOTES, EDIT, AGAIN, answer("Someone made it 365.")])
    theirs = "Data is kept for 365 days.\n"
    _after_one_edit(runtime(model), workspace, lambda: (workspace / "notes.md").write_text(theirs))
    assert "365" in _last_result(model)


def test_other_files_stay_read_once(runtime: Make, workspace: Path) -> None:
    (workspace / "other.md").write_text("unrelated\n")
    other = call("read_workspace_file", path="other.md")
    model = ScriptedModel([other, EDIT, other, answer("Changed to 90.")])
    assert _after_one_edit(runtime(model), workspace, lambda: None) == "completed"
    assert "Identical call" in _last_result(model)
