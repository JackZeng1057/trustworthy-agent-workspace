"""Regression checks for the faults a code review found on 2026-12-01 (design.md 9.60)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from taw.actions.service import ActionService, Proposal
from taw.adapters.action_store import SqliteActionStore
from taw.adapters.keyword_index import KeywordIndex
from taw.adapters.vector_index import VectorIndex
from taw.adapters.workspace import Workspace
from taw.domain.actions import ActionError
from taw.domain.budget import BudgetExceeded, before_model_call, before_tool_call, empty_counters
from taw.domain.contract import Budget, make_contract
from taw.domain.messages import ModelRequest, ModelResponse, ToolCall
from taw.domain.tools import ToolFailure
from taw.harness.graph import run_contract
from taw.retrieval.service import Retriever
from taw.runtime import Runtime
from taw.tools import mcp_tools
from tests_public.scripted import ScriptedModel, answer, call

HEADERS = {"Authorization": "Bearer t"}


@pytest.fixture
def page(runtime: Callable[[ScriptedModel], Runtime]) -> Iterator[tuple[Any, Runtime]]:
    from fastapi.testclient import TestClient  # noqa: PLC0415  (api extra)

    from taw.api import ApiSettings, create_app  # noqa: PLC0415

    rt = runtime(ScriptedModel([answer("ok")]))
    rt.configured = True
    with TestClient(create_app(rt, ApiSettings(token="t"))) as client:
        yield client, rt


def test_the_page_route_serves_only_its_own_file(page: Any, tmp_path: Path) -> None:
    client, _rt = page
    secret = tmp_path / "secret.html"
    secret.write_text("<b>OUTSIDE</b>", encoding="utf-8")
    answered = client.get("/", params={"n": str(secret)})  # once chose the file to read
    assert answered.status_code == 200 and "OUTSIDE" not in answered.text


def test_a_refused_first_question_leaves_no_empty_conversation(page: Any) -> None:
    client, _rt = page
    missing = {"name": "gone.txt", "sha256": "0" * 64}
    asked = client.post(
        "/ui/conversations/ask",
        headers=HEADERS,
        json={"objective": "hello", "attachments": [missing]},
    )
    assert asked.status_code == 422
    assert client.get("/ui/conversations", headers=HEADERS).json() == []


def test_undo_never_removes_a_file_taw_did_not_write(tmp_path: Path, workspace: Path) -> None:
    actions = ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))
    record = actions.propose(Proposal(str(workspace), "new.md", "same\n", "propose"))
    # Someone made it so before the approval (bytes: Windows text mode would add \r).
    (workspace / "new.md").write_bytes(b"same\n")
    actions.approve(actions.challenge(record.action.id), "user:test")
    assert actions.commit(record.action.id).action.status == "verified"
    with pytest.raises(ActionError, match="did not write"):
        actions.rollback(record.action.id, "user:test")
    assert (workspace / "new.md").read_bytes() == b"same\n"


def test_a_written_file_is_still_undone(tmp_path: Path, workspace: Path) -> None:
    actions = ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))
    record = actions.propose(Proposal(str(workspace), "new.md", "mine\n", "propose"))
    actions.approve(actions.challenge(record.action.id), "user:test")
    actions.commit(record.action.id)
    assert actions.rollback(record.action.id, "user:test").action.status == "rolled_back"
    assert not (workspace / "new.md").exists()


def test_undo_is_safe_if_audit_write_is_interrupted(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "actions.sqlite"
    target = workspace / "new.md"
    store = SqliteActionStore(db)
    actions = ActionService(store)
    proposal = actions.propose(Proposal(str(workspace), target.name, "same\n", "propose"))
    action_id = proposal.action.id
    actions.approve(actions.challenge(action_id), "user:test")
    target.write_bytes(b"same\n")

    def interrupted(_id: str, _type: str, _at: float, _payload: dict[str, Any]) -> None:
        raise RuntimeError("audit was interrupted")

    monkeypatch.setattr(store, "audit", interrupted)
    with pytest.raises(RuntimeError, match="audit was interrupted"):
        actions.commit(action_id)
    store.close()

    reopened = SqliteActionStore(db)
    try:
        saved = reopened.get(action_id)
        assert saved is not None and saved.action.status == "verified" and saved.written is False
        with pytest.raises(ActionError, match="did not write"):
            ActionService(reopened).rollback(action_id, "user:test")
        assert target.read_bytes() == b"same\n"
    finally:
        reopened.close()


def test_an_mcp_call_that_timed_out_in_the_queue_never_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_tools, "CALL_TIMEOUT_S", 0.05)
    mcp = mcp_tools.McpTools()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    mcp._queues["slow"] = queue  # a server busy with another call: nobody takes the job yet
    with pytest.raises(ToolFailure, match="it was not run"):
        mcp.call("slow", "send", {"text": "hi"})
    _name, _args, done, _check_lease = asyncio.run_coroutine_threadsafe(
        queue.get(), mcp._loop
    ).result(5)
    assert not done.set_running_or_notify_cancel()  # what the server loop checks first
    mcp.close(0)


def test_an_organization_cap_limits_calls_even_in_completion_mode() -> None:
    budget = Budget(max_model_calls=2, max_tool_calls=1)  # completion: no count limit
    counters = before_model_call(budget, before_model_call(budget, empty_counters()))
    assert before_model_call(budget, counters)["model_calls"] == 3  # a person's own task
    with pytest.raises(BudgetExceeded):
        before_model_call(budget, counters, hard=True)
    with pytest.raises(BudgetExceeded):
        before_tool_call(budget, before_tool_call(budget, empty_counters()), hard=True)


def test_tool_budget_ends_the_run_without_sending_incomplete_tool_results(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    def batch(_request: ModelRequest) -> ModelResponse:
        calls: tuple[ToolCall, ...] = (
            {"name": "read_workspace_file", "id": "one", "arguments": {"path": "notes.md"}},
            {"name": "read_workspace_file", "id": "two", "arguments": {"path": "notes.md"}},
        )
        return ModelResponse(tool_calls=calls)

    model = ScriptedModel([batch])
    rt = runtime(model)
    contract = make_contract(
        "Read notes",
        workspace_root=str(workspace),
        budget=Budget(execution_mode="bounded", max_tool_calls=1),
    )
    result = run_contract(contract, rt.deps, rt.saver)
    assert result.status == "budget_exceeded"
    assert result.counters["tool_calls"] == len(model.requests) == 1
    assert "Tool call budget exceeded" in result.error


def test_an_approval_that_lands_before_the_pause_is_saved_still_resumes(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    from taw.web.runner import TaskRunner  # noqa: PLC0415  (api extra)

    model = ScriptedModel(
        [call("propose_file_write", path="new.md", content="hi\n"), answer("written")]
    )
    rt = runtime(model)
    contract = make_contract("write new.md", workspace_root=str(workspace), autonomy="propose")
    paused = run_contract(contract, rt.deps, rt.saver)
    assert paused.status == "awaiting_approval"
    (record,) = rt.actions.listing(task_id=paused.task_id)
    rt.actions.approve(rt.actions.challenge(record.action.id), "user:test")  # no resume asked
    runner = TaskRunner(rt, workers=1)
    try:
        runner.submit(paused.task_id, lambda: None)  # the run that saved the pause ends now
        deadline = time.monotonic() + 20
        while (view := runner.view(paused.task_id)) and view.status != "completed":
            assert time.monotonic() < deadline, view.status
            time.sleep(0.05)
    finally:
        runner.close()
    assert (workspace / "new.md").read_text(encoding="utf-8") == "hi\n"


class BrokenEmbedder:
    model_id = "broken"

    def embed(self, texts: Any, *, query: bool) -> list[list[float]]:
        raise RuntimeError("the local model could not load")


def test_vectors_asked_for_by_name_fail_fast_when_indexing_failed(
    tmp_path: Path, workspace: Path
) -> None:
    vector = VectorIndex(tmp_path / "vectors", "broken")
    keyword = KeywordIndex(tmp_path / "kw.sqlite")
    retriever = Retriever(Workspace(str(workspace)), keyword, vector, BrokenEmbedder())
    started = time.monotonic()
    with pytest.raises(ValueError, match="could not load"):
        retriever.search("ledger", mode="vector")
    assert time.monotonic() - started < 10
    assert retriever.search("ledger").mode == "keyword"  # the default still answers
    retriever.close()
