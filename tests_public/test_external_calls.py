"""Tools that may change another system wait for a person (design.md 5.3).

Runs a real stdio MCP server (`crm_server.py`) whose one tool appends to a file,
so each check sees whether, and how often, the call really ran.
"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from taw import action_cli
from taw.actions.service import Challenge
from taw.domain.actions import ActionError
from taw.domain.contract import make_contract
from taw.harness.graph import resume_task, run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer, call, last_tool_result

pytest.importorskip("mcp")
SERVER = Path(__file__).with_name("crm_server.py").resolve()
TOOL = "mcp_crm_send_note"
Make = Callable[[ScriptedModel], Runtime]


@pytest.fixture
def notes(tmp_path: Path) -> Callable[[bool], Path]:
    """Write the MCP config (read-only or not); returns the file the tool writes to."""

    def configure(read_only: bool = False) -> Path:
        sent = tmp_path / "sent.txt"
        spec = {
            "command": sys.executable,
            "args": [str(SERVER)],
            "read_only": read_only,
            "env": {"NOTES_FILE": str(sent)},
        }
        (tmp_path / "mcp.json").write_text(json.dumps({"servers": {"crm": spec}}))
        return sent

    return configure


def sent(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_observe_tasks_are_not_offered_a_tool_that_may_write(
    runtime: Make, notes: Callable[[bool], Path]
) -> None:
    out = notes(False)
    model = ScriptedModel([answer("cannot send from here")])
    rt = runtime(model)
    assert TOOL in rt.deps.catalog.names()  # connected, just not offered
    result = run_contract(make_contract("tell the customer hello"), rt.deps, rt.saver)
    assert result.status == "completed" and TOOL not in model.offered() and sent(out) == []


def test_a_write_runs_once_only_after_approval_with_the_arguments_shown(
    runtime: Make, notes: Callable[[bool], Path]
) -> None:
    out = notes(False)
    model = ScriptedModel([call(TOOL, text="hello customer"), answer("sent")])
    rt = runtime(model)
    contract = make_contract("tell the customer hello", autonomy="execute_safe")
    paused = run_contract(contract, rt.deps, rt.saver)
    assert paused.status == "awaiting_approval" and sent(out) == []  # even under execute_safe
    (record,) = rt.actions.listing(task_id=paused.task_id)
    assert (record.action.operation, record.action.path) == ("call", TOOL)
    assert json.loads(record.diff) == {"text": "hello customer"}  # what the person reviews
    with pytest.raises(ActionError, match="not bound"):
        rt.actions.approve(Challenge(record.action.id, record.action.proposal_hash, "x" * 32), "u")
    rt.actions.approve(rt.actions.challenge(record.action.id), "user:test")
    done = resume_task(paused.task_id, rt.deps, rt.saver)
    assert done.status == "completed" and sent(out) == ["hello customer"]
    told = last_tool_result(model.requests[1])
    assert told["status"] == "verified" and told["result"]["content"] == "sent: hello customer"
    assert rt.actions.start_call(record.action.id).action.status == "verified"  # not run again
    with pytest.raises(ActionError, match="cannot be undone"):
        rt.actions.rollback(record.action.id, "user:test")


def test_a_rejected_write_never_runs(runtime: Make, notes: Callable[[bool], Path]) -> None:
    out = notes(False)
    model = ScriptedModel([call(TOOL, text="hello"), answer("not sent")])
    rt = runtime(model)
    paused = run_contract(make_contract("say hello", autonomy="propose"), rt.deps, rt.saver)
    (record,) = rt.actions.listing(task_id=paused.task_id)
    rt.actions.reject(record.action.id, "user:test")
    done = resume_task(paused.task_id, rt.deps, rt.saver)
    assert done.status == "completed" and sent(out) == []
    assert last_tool_result(model.requests[1])["status"] == "rejected"


def test_the_terminal_asks_about_a_call_not_a_file_change(
    runtime: Make,
    notes: Callable[[bool], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    # capfd, not capsys: the MCP server's stderr needs a real file descriptor.
    notes(False)
    rt = runtime(ScriptedModel([call(TOOL, text="hello")]))
    paused = run_contract(make_contract("say hello", autonomy="propose"), rt.deps, rt.saver)
    (record,) = rt.actions.listing(task_id=paused.task_id)
    asked: list[str] = []

    def reply(prompt: str) -> str:
        asked.append(prompt)
        return "y"

    monkeypatch.setattr("builtins.input", reply)
    action_cli._approve(rt.actions, record, assume_yes=False, actor="user:test")
    shown = capfd.readouterr().out
    assert "不能撤销" in asked[0] and "修改" not in asked[0]
    assert "执行这次调用" in shown and "写入" not in shown


def test_a_call_cut_off_mid_run_is_not_run_again(
    runtime: Make, notes: Callable[[bool], Path]
) -> None:
    notes(False)
    rt = runtime(ScriptedModel([call(TOOL, text="hello")]))
    paused = run_contract(make_contract("say hello", autonomy="propose"), rt.deps, rt.saver)
    (record,) = rt.actions.listing(task_id=paused.task_id)
    rt.actions.approve(rt.actions.challenge(record.action.id), "user:test")
    rt.actions.start_call(record.action.id)  # as if the process died during the call
    again = rt.actions.start_call(record.action.id)
    assert again.action.status == "failed"  # reported as "may have run", never repeated


def test_a_read_only_server_runs_at_once(runtime: Make, notes: Callable[[bool], Path]) -> None:
    out = notes(True)  # the person vouched for it in the config
    model = ScriptedModel([call(TOOL, text="lookup"), answer("ok")])
    rt = runtime(model)
    result = run_contract(make_contract("look it up"), rt.deps, rt.saver)
    assert result.status == "completed" and sent(out) == ["lookup"]
    assert rt.actions.listing(task_id=result.task_id) == []


def test_concurrent_reloads_do_not_fail(runtime: Make, notes: Callable[[bool], Path]) -> None:
    notes(False)
    rt = runtime(ScriptedModel([]))
    errors: list[BaseException] = []

    def reload() -> None:
        try:
            rt.reload_mcp()
        except BaseException as error:  # collected for the assertion
            errors.append(error)

    threads = [threading.Thread(target=reload) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == [] and TOOL in rt.deps.catalog.names()
