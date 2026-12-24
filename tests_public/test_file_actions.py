"""File changes go through a proposal a person approves (design.md 5.6)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from taw.actions.service import ActionService, Challenge, Proposal
from taw.adapters.action_store import SqliteActionStore
from taw.domain import testing
from taw.domain.actions import ActionError, ActionRecord, Autonomy
from taw.domain.contract import make_contract
from taw.domain.execution import Capabilities
from taw.harness.graph import resume_task, run_contract
from taw.runtime import Runtime
from taw.tools.test_tool import register_test_tool
from tests_public.scripted import ScriptedModel, answer, call, last_tool_result


def service(tmp_path: Path) -> ActionService:
    return ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))


def propose(
    actions: ActionService, root: Path, path: str, text: str, autonomy: Autonomy = "propose"
) -> ActionRecord:
    return actions.propose(Proposal(str(root), path, text, autonomy))


def test_nothing_is_written_until_approved_and_it_can_be_undone(
    tmp_path: Path, workspace: Path
) -> None:
    actions = service(tmp_path)
    record = propose(actions, workspace, "notes.md", "new text\n")
    assert (workspace / "notes.md").read_text().startswith("Ledger")  # still the old text
    with pytest.raises(ActionError, match="Cannot commit from proposed"):
        actions.commit(record.action.id)
    actions.approve(actions.challenge(record.action.id), "user:test")
    assert actions.commit(record.action.id).action.status == "verified"
    assert (workspace / "notes.md").read_text() == "new text\n"
    assert actions.rollback(record.action.id, "user:test").action.status == "rolled_back"
    assert (workspace / "notes.md").read_text().startswith("Ledger")


def test_an_approval_is_bound_to_one_nonce_that_works_once(tmp_path: Path, workspace: Path) -> None:
    actions = service(tmp_path)
    record = propose(actions, workspace, "notes.md", "new text\n")
    issued = actions.challenge(record.action.id)
    for wrong in (
        Challenge(record.action.id, issued.proposal_hash, "x" * 32),  # guessed nonce
        Challenge(record.action.id, "0" * 64, issued.nonce),  # another proposal's hash
    ):
        with pytest.raises(ActionError, match="not bound"):
            actions.approve(wrong, "user:test")
    newer = actions.challenge(record.action.id)  # a fresh challenge retires the old nonce
    with pytest.raises(ActionError, match="not bound"):
        actions.approve(issued, "user:test")
    actions.approve(newer, "user:test")
    with pytest.raises(ActionError):  # replaying the used approval
        actions.approve(newer, "user:test")


def test_a_file_changed_after_the_proposal_is_not_overwritten(
    tmp_path: Path, workspace: Path
) -> None:
    actions = service(tmp_path)
    record = propose(actions, workspace, "notes.md", "new text\n")
    actions.approve(actions.challenge(record.action.id), "user:test")
    (workspace / "notes.md").write_text("someone else edited this\n")
    with pytest.raises(ActionError, match="changed"):
        actions.commit(record.action.id)
    assert (workspace / "notes.md").read_text() == "someone else edited this\n"
    assert actions.get(record.action.id).action.status == "stale"  # type: ignore[union-attr]


def test_undo_refuses_a_file_changed_since_it_was_written(tmp_path: Path, workspace: Path) -> None:
    actions = service(tmp_path)
    record = propose(actions, workspace, "notes.md", "new text\n")
    actions.approve(actions.challenge(record.action.id), "user:test")
    actions.commit(record.action.id)
    (workspace / "notes.md").write_text("edited after the write\n")
    with pytest.raises(ActionError, match="changed"):
        actions.rollback(record.action.id, "user:test")
    assert (workspace / "notes.md").read_text() == "edited after the write\n"


@pytest.mark.parametrize(
    "path", ["../outside.md", "/etc/hosts.md", "escape.md", ".git/config.md", "tool.exe"]
)
def test_writes_cannot_leave_the_workspace_or_touch_odd_files(
    tmp_path: Path, workspace: Path, path: str
) -> None:
    with pytest.raises(ActionError):
        propose(service(tmp_path), workspace, path, "x\n")
    assert (tmp_path / "secret.md").read_text() == "TOP-SECRET-VALUE"


def test_autonomy_levels(tmp_path: Path, workspace: Path) -> None:
    actions = service(tmp_path)
    with pytest.raises(ActionError, match="Observe"):
        propose(actions, workspace, "new.md", "x\n", "observe")
    created = propose(actions, workspace, "new.md", "x\n", "execute_safe")
    assert created.action.status == "approved"  # a new file is low risk: no question asked
    replaced = propose(actions, workspace, "notes.md", "x\n", "execute_safe")
    assert replaced.action.status == "proposed"  # replacing a file still asks


def test_a_run_pauses_and_the_model_cannot_approve_its_own_change(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    model = ScriptedModel(
        [
            call("propose_file_write", path="notes.md", content="new text\n"),
            answer("done"),
        ]
    )
    rt = runtime(model)
    contract = make_contract("rewrite notes", workspace_root=str(workspace), autonomy="propose")
    paused = run_contract(contract, rt.deps, rt.saver)
    assert paused.status == "awaiting_approval"
    assert not any("approve" in name or "commit" in name for name in rt.deps.catalog.names())
    assert (workspace / "notes.md").read_text().startswith("Ledger")
    (record,) = rt.actions.listing(task_id=paused.task_id)
    rt.actions.approve(rt.actions.challenge(record.action.id), "user:test")
    done = resume_task(paused.task_id, rt.deps, rt.saver)
    assert done.status == "completed" and (workspace / "notes.md").read_text() == "new text\n"
    assert last_tool_result(model.requests[1])["status"] == "verified"


def test_read_only_tasks_are_not_offered_the_write_tools(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    model = ScriptedModel([answer("ok")])
    rt = runtime(model)
    run_contract(make_contract("look", workspace_root=str(workspace)), rt.deps, rt.saver)
    assert not model.offered() & {"propose_file_write", "propose_file_edit"}


class _Terminal:
    """Just enough of a chat session for `chat_actions.review`: scripted replies, kept output."""

    def __init__(self, actions: ActionService, replies: list[str]) -> None:
        self.runtime = self
        self.actions, self.actor, self.color = actions, "user:test", False
        self.replies = replies
        self.said: list[str] = []

    def say(self, text: str, _tone: str = "") -> None:
        self.said.append(text)

    def read(self, _prompt: str) -> str:
        return self.replies.pop(0)


def test_the_terminal_approves_only_what_it_showed_in_full(tmp_path: Path, workspace: Path) -> None:
    from taw.chat_actions import DIFF_LINES, review  # noqa: PLC0415

    actions = service(tmp_path)
    long = "".join(f"line {i}\n" for i in range(DIFF_LINES + 20))
    record = actions.propose(Proposal(str(workspace), "notes.md", long, "propose", task_id="t1"))
    yes = _Terminal(actions, ["y"])
    assert review(yes, "t1") is False  # type: ignore[arg-type]  # left undecided, not approved
    assert actions.get(record.action.id).action.status == "proposed"  # type: ignore[union-attr]
    assert any("taw action approve" in line for line in yes.said)
    assert review(_Terminal(actions, ["n"]), "t1") is True  # type: ignore[arg-type]
    assert actions.get(record.action.id).action.status == "rejected"  # type: ignore[union-attr]


class _Runner:
    """Says tests can run here; none is run."""

    def capabilities(self) -> Capabilities:
        return Capabilities(backend="oci-container", available=True, reason="test")

    def run(self, workspace_root: Path, request: testing.TestRequest) -> testing.TestRun:
        raise AssertionError("no test may run here")


@pytest.mark.parametrize(
    ("path", "tests", "hinted"),
    [
        ("test_repro.py", True, True),
        ("tests/reproduce_bug.py", True, True),
        ("check_repro.py", True, True),
        ("notes.md", True, False),
        ("tests/test_views.py", True, False),
        ("test_repro.py", False, False),  # no run_tests here, so nowhere to point
    ],
)
def test_a_one_off_test_file_is_pointed_at_scratch_files(
    runtime: Callable[[ScriptedModel], Runtime],
    workspace: Path,
    path: str,
    tests: bool,
    hinted: bool,
) -> None:
    """design.md 9.52: 3 of 25 SWE-bench tasks left test_repro.py in the repository."""
    (workspace / "tests").mkdir(exist_ok=True)
    model = ScriptedModel([call("propose_file_write", path=path, content="x = 1\n"), answer("ok")])
    rt = runtime(model)
    if tests:
        register_test_tool(rt.deps.catalog, _Runner())
    contract = make_contract("fix it", workspace_root=str(workspace), autonomy="propose")
    paused = run_contract(contract, rt.deps, rt.saver)
    (record,) = rt.actions.listing(task_id=paused.task_id)
    rt.actions.reject(record.action.id, "user:test")
    resume_task(paused.task_id, rt.deps, rt.saver)
    told = last_tool_result(model.requests[1])
    assert told["status"] == "rejected" and ("scratch_files" in told.get("scratch", "")) is hinted
