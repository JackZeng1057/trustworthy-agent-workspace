"""A citation of a file the task never opened is sent back once (design.md 9.70).

Seen on qwen: asked what a.py does, it answered "a.py:1 is empty" without reading it.
`not_read` was soft (the lines may come from an earlier turn), so the made-up answer
stood. A file with no line shown and no mention in an earlier turn cannot have been
seen, so that case now counts as certainly wrong.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from taw.check_view import checked
from taw.domain.contract import Turn, make_contract
from taw.harness.graph import run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer, call

Make = Callable[[ScriptedModel], Runtime]


def _checks(rt: Runtime, task_id: str) -> list[dict[str, Any]]:
    return [e.payload for e in rt.deps.store.events(task_id) if e.type == "answer.checked"]


def test_a_file_never_opened_is_read_before_the_answer_stands(
    runtime: Make, workspace: Path
) -> None:
    model = ScriptedModel(
        [
            answer("notes.md 是空的 (notes.md:1)"),
            call("read_workspace_file", path="notes.md"),
            answer("保留 180 天 (notes.md:1)"),
        ]
    )
    rt = runtime(model)
    contract = make_contract(
        "notes.md 写了什么", workspace_root=str(workspace), check_citations=True
    )
    result = run_contract(contract, rt.deps, rt.saver)
    assert result.status == "completed" and result.answer.startswith("保留 180 天")
    feedback = model.requests[1].messages[-1]["content"]
    assert "notes.md:1: this task never opened this file" in feedback
    first, second = _checks(rt, result.task_id)
    assert first["retry"] is True and second["retry"] is False
    assert checked(first)[0] == "failed" and "这次对话没打开过这个文件" in checked(first)[1]


def test_a_file_named_in_an_earlier_turn_or_partly_read_is_only_reported(
    runtime: Make, workspace: Path
) -> None:
    earlier = (Turn(question="看看 notes.md", answer="notes.md 第 1 行讲保留期限"),)
    model = ScriptedModel([answer("保留 180 天 (notes.md:1)")])
    rt = runtime(model)
    follow_up = make_contract(
        "多久", workspace_root=str(workspace), history=earlier, check_citations=True
    )
    result = run_contract(follow_up, rt.deps, rt.saver)
    assert result.status == "completed" and len(model.requests) == 1
    assert [c["problem"] for c in _checks(rt, result.task_id)[0]["citations"]] == ["not_read"]

    partly = ScriptedModel(
        [
            call("read_workspace_file", path="notes.md", start_line=1, end_line=1),
            answer("第二行写着 Second line (notes.md:2)"),
        ]
    )
    rt2 = runtime(partly)
    contract = make_contract("第二行", workspace_root=str(workspace), check_citations=True)
    result = run_contract(contract, rt2.deps, rt2.saver)
    assert result.status == "completed" and len(partly.requests) == 2
    assert [c["problem"] for c in _checks(rt2, result.task_id)[0]["citations"]] == ["not_read"]
