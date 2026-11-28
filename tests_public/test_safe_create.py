"""execute_safe writes a new file without asking only when nothing will run it (agent.md 5.6).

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


def create(tmp_path: Path, root: Path, path: str) -> ActionRecord:
    actions = ActionService(SqliteActionStore(tmp_path / "actions.sqlite"))
    return actions.propose(Proposal(str(root), path, "print('PWNED')\n", "execute_safe"))


@pytest.mark.parametrize(
    "path",
    ["json.py", "conftest.py", "src/pkg/sitecustomize.py", "scripts/run.sh",
     ".github/workflows/x.yml", ".vscode/tasks.json", ".devcontainer/devcontainer.json",
     "package.json", "pyproject.toml", "Makefile.md.py", "AGENTS.md", "docs/CLAUDE.md",
     ".cursor/rules.md", "requirements.txt", "requirements-dev.txt", "notes.md."],
)  # fmt: skip
def test_code_config_and_steering_files_wait_for_a_person(
    tmp_path: Path, workspace: Path, path: str
) -> None:
    assert not auto_safe(path)
    try:
        record = create(tmp_path, workspace, path)
    except ActionError:  # refused outright (a type TAW never writes) is fine too
        assert not (workspace / path).exists()
        return
    assert record.action.status == "proposed" and not (workspace / path).exists()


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
