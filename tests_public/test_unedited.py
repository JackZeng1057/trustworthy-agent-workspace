"""A change asked for but never proposed goes back once (design.md 9.79).

Seen with qwen-plus on SWE-bench: asked to fix an issue, it explained the fix and stopped
without proposing it in 9 of 17 tasks, and those tasks counted as completed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from taw.check_view import checked
from taw.domain.contract import make_contract
from taw.domain.skills import Mode
from taw.harness.graph import RunResult, run_contract
from taw.harness.unedited import UNEDITED_NOTE
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer, call

Make = Callable[[ScriptedModel], Runtime]


def _ask(rt: Runtime, workspace: Path, request: str, mode: Mode = "general") -> RunResult:
    contract = make_contract(request, workspace_root=str(workspace), autonomy="propose", mode=mode)
    return run_contract(contract, rt.deps, rt.saver)


def test_a_fix_that_is_only_described_goes_back_once(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel(
        [
            answer("Change line 1 of notes.md to say 90 days."),
            answer("No change is needed: the file already says what was asked."),
        ]
    )
    rt = runtime(model)
    result = _ask(rt, workspace, "Fix notes.md so it says 90 days")
    assert result.status == "completed"
    assert model.requests[1].messages[-1]["content"] == UNEDITED_NOTE
    assert len(model.requests) == 2  # the second answer stands, change or not
    events = rt.deps.store.events(result.task_id)
    first = next(e.payload for e in events if e.type == "answer.checked")
    assert first["retry"] is True
    assert checked(first) == ("failed", "输出检查没通过：没提出任何修改；已让模型改一次")


def test_a_proposed_change_is_not_sent_back(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel(
        [
            call("propose_file_edit", path="notes.md", old_text="180", new_text="90"),
            answer("Proposed the change."),
        ]
    )
    rt = runtime(model)
    result = _ask(rt, workspace, "Fix notes.md so it says 90 days")
    assert result.status == "awaiting_approval"
    assert all(UNEDITED_NOTE not in str(r.messages) for r in model.requests)


def test_a_question_without_change_words_is_answered_as_is(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([answer("It keeps ledger data for 180 days.")])
    rt = runtime(model)
    result = _ask(rt, workspace, "How long is ledger data kept?")
    assert result.status == "completed" and len(model.requests) == 1


def test_the_work_mode_counts_as_asking_for_a_change(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([answer("Line 1 should say 90 days."), answer("Done explaining.")])
    rt = runtime(model)
    result = _ask(rt, workspace, "notes.md should say 90 days", mode="work")
    assert result.status == "completed" and len(model.requests) == 2
    assert model.requests[1].messages[-1]["content"] == UNEDITED_NOTE
