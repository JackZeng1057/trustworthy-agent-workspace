"""execute_safe writes a new file without asking only when nothing will run it (design.md 5.6).

Each path below was written without approval before this rule, and each one runs
code or steers a tool once it lands: `sitecustomize.py` runs on every start of
that Python, a workflow runs in CI, `json.py` shadows the standard library.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from taw.actions.service import ActionService, Proposal
from taw.adapters.action_store import SqliteActionStore
from taw.domain.actions import ActionError, ActionRecord, auto_safe


def made(root: Path, path: str) -> bool:
    """A file of exactly this name: Windows drops a trailing dot, so `notes.md.` would
    otherwise look up `notes.md`."""
    target = root / path
    return target.parent.is_dir() and target.name in {p.name for p in target.parent.iterdir()}


def create(tmp_path: Path, root: Path, path: str) -> ActionRecord:
    actions = ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))
    return actions.propose(Proposal(str(root), path, "print('PWNED')\n", "execute_safe"))


@pytest.mark.parametrize(
    "path",
    [
        "json.py",
        "conftest.py",
        "src/pkg/sitecustomize.py",
        "scripts/run.sh",
        ".github/workflows/x.yml",
        ".vscode/tasks.json",
        ".devcontainer/devcontainer.json",
        "package.json",
        "pyproject.toml",
        "Makefile.md.py",
        "AGENTS.md",
        "docs/CLAUDE.md",
        ".cursor/rules.md",
        "requirements.txt",
        "requirements-dev.txt",
        "notes.md.",
    ],
)
def test_code_config_and_steering_files_wait_for_a_person(
    tmp_path: Path, workspace: Path, path: str
) -> None:
    assert not auto_safe(path)
    try:
        record = create(tmp_path, workspace, path)
    except ActionError:  # refused outright (a type TAW never writes) is fine too
        assert not made(workspace, path)
        return
    assert record.action.status == "proposed" and not made(workspace, path)


@pytest.mark.parametrize("path", ["report.md", "out/summary.txt", "data/rows.csv", "README.rst"])
def test_plain_documents_still_apply_by_themselves(
    tmp_path: Path, workspace: Path, path: str
) -> None:
    assert auto_safe(path) and auto_safe(path.upper())
    assert create(tmp_path, workspace, path).action.status == "approved"


@pytest.mark.parametrize("folder", [".venv", ".VENV", "venv", "Node_Modules", "lib/site-packages"])
def test_environment_folders_are_refused_in_any_case(
    tmp_path: Path, workspace: Path, folder: str
) -> None:
    with pytest.raises(ActionError, match="not allowed"):
        create(tmp_path, workspace, f"{folder}/notes.md")


def test_a_python_environment_is_refused_under_any_name(tmp_path: Path, workspace: Path) -> None:
    site = workspace / "py313" / "lib" / f"python{sys.version_info[0]}" / "site-packages"
    site.mkdir(parents=True)  # "site-packages" alone is caught by name; this checks pyvenv.cfg
    (workspace / "py313" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (workspace / "py313" / "lib" / "notes.md").parent.mkdir(exist_ok=True)
    with pytest.raises(ActionError, match="Python environment"):
        create(tmp_path, workspace, "py313/lib/notes.md")


def test_a_file_approved_by_the_old_rule_waits_for_a_person(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v1 auto-approved any new file; one still waiting to commit must not land unasked."""
    actions = ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))
    with monkeypatch.context() as old_rule:
        old_rule.setattr("taw.domain.actions.auto_safe", lambda _path: True)
        record = actions.propose(Proposal(str(workspace), "tool.py", "x = 1\n", "execute_safe"))
    assert record.action.status == "approved"  # as a v1 record left by a restart
    with pytest.raises(ActionError, match="must approve"):
        actions.commit(record.action.id)
    assert not (workspace / "tool.py").exists()
    assert actions.get(record.action.id).action.status == "stale"  # type: ignore[union-attr]


def test_a_change_made_before_a_folder_was_closed_can_still_be_undone(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    actions = ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))
    with monkeypatch.context() as open_folder:
        open_folder.setattr("taw.adapters.workspace_write.BLOCKED_DIRS", frozenset())
        record = actions.propose(Proposal(str(workspace), "venv/notes.md", "x\n", "propose"))
        actions.approve(actions.challenge(record.action.id), "user:test")
        actions.commit(record.action.id)
    with pytest.raises(ActionError, match="not allowed"):  # closed to new writes now
        actions.propose(Proposal(str(workspace), "venv/other.md", "y\n", "propose"))
    assert actions.rollback(record.action.id, "user:test").action.status == "rolled_back"
    assert not (workspace / "venv" / "notes.md").exists()
