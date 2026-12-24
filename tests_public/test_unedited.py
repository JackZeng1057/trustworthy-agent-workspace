"""A change asked for but never proposed goes back once (design.md 9.79).

Seen with qwen-plus on SWE-bench: asked to fix an issue, it explained the fix and stopped
without proposing it in 9 of 17 tasks, and those tasks counted as completed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from taw.check_view import checked
from taw.domain.checks import OutputChecks
from taw.domain.contract import make_contract
from taw.domain.skills import Mode
from taw.harness.graph import RunResult, resume_task, run_contract
from taw.harness.unedited import UNEDITED_NOTE, wants_change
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
    assert len(model.requests) == 2  # sent back once only
    assert result.answer == (  # both are kept: what was explained, and why nothing changed
        "Change line 1 of notes.md to say 90 days.\n\n"
        "No change is needed: the file already says what was asked."
    )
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


def test_a_change_made_after_the_note_replaces_the_answer(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel(
        [
            answer("Line 1 should say 90 days."),
            call("propose_file_edit", path="notes.md", old_text="180", new_text="90"),
            answer("Line 1 now says 90 days."),
        ]
    )
    rt = runtime(model)
    paused = _ask(rt, workspace, "Fix notes.md so it says 90 days")
    record = rt.actions.listing(task_id=paused.task_id)[0]
    rt.actions.approve(rt.actions.challenge(record.action.id), "user:test")
    done = resume_task(paused.task_id, rt.deps, rt.saver)
    assert done.status == "completed" and done.answer == "Line 1 now says 90 days."


def test_an_answer_with_a_set_format_is_kept_alone(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([answer('{"days": 180}'), answer("No change is needed.")])
    rt = runtime(model)
    contract = make_contract(
        "Read notes.md and give the days as JSON",
        workspace_root=str(workspace),
        autonomy="propose",
        mode="work",
        output_checks=OutputChecks(json_keys=("days",)),
    )
    result = run_contract(contract, rt.deps, rt.saver)
    assert result.status == "completed" and result.answer == '{"days": 180}'


def test_a_question_without_change_words_is_answered_as_is(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([answer("It keeps ledger data for 180 days.")])
    rt = runtime(model)
    result = _ask(rt, workspace, "How long is ledger data kept?")
    assert result.status == "completed" and len(model.requests) == 1


def test_the_work_mode_counts_as_asking_for_a_change(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([answer("Line 1 should say 90 days."), answer("No edit is needed.")])
    rt = runtime(model)
    result = _ask(rt, workspace, "notes.md should say 90 days", mode="work")
    assert result.status == "completed" and len(model.requests) == 2
    assert result.answer == "Line 1 should say 90 days.\n\nNo edit is needed."
    assert model.requests[1].messages[-1]["content"] == UNEDITED_NOTE


@pytest.mark.parametrize(
    "request_text",
    [
        "第二行写了什么",
        "notes.md 里写的是什么",
        "这次修改了哪几处",
        "帮我写这周的周报",
        "以后周报都这样写",
        "Write a short poem",
    ],
)
def test_asking_about_text_or_for_a_text_is_not_a_change(request_text: str) -> None:
    assert not wants_change(request_text)


@pytest.mark.parametrize(
    "request_text",
    [
        "写一个 check.py",
        "写一份 交接说明.md",
        "帮我写个登录接口",
        "把周报保存下来",
        "把第二行写的日期改成 90 天",
        "看看写了什么，再修好它",
        "write a test for the parser",
        "Fix the typo",
    ],
)
def test_a_change_to_files_still_counts(request_text: str) -> None:
    assert wants_change(request_text)


def test_a_question_about_what_is_written_costs_one_call(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([answer("Second line")])
    result = _ask(runtime(model), workspace, "第二行写了什么")
    assert (result.status, result.answer, len(model.requests)) == ("completed", "Second line", 1)
