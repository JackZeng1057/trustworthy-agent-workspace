"""What a tool says about itself and about bad arguments: a wrong guess costs a model call."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from taw.domain.execution import Capabilities, Command, ExecutionResult
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.action_tools import register_action_tools
from taw.tools.catalog import RegisteredTool, ToolCatalog
from taw.tools.shell_tool import RUN_SHELL, register_shell_tool


class FakeSandbox:
    def __init__(self, commands: tuple[str, ...]) -> None:
        self.commands = commands

    def capabilities(self) -> Capabilities:
        return Capabilities(
            backend="oci-container", available=True, reason="test", commands=self.commands
        )

    def run(self, workspace_root: Path, command: Command) -> ExecutionResult:
        raise AssertionError("nothing may run in these tests")


def _shell(*commands: str, tests: bool = True) -> tuple[ToolCatalog, str]:
    catalog = ToolCatalog()
    register_shell_tool(catalog, FakeSandbox(commands), tests=tests)
    manifest = catalog.manifest(RUN_SHELL)
    assert manifest
    return catalog, manifest.description


def test_the_shell_tool_names_only_what_is_installed_and_points_to_run_tests() -> None:
    _, here = _shell("git", "ls")
    assert "exist: git, ls (" in here and " rg" not in here
    assert "cannot run python" in here and "run_tests" in here
    _, unknown = _shell()  # a container's image cannot be looked into: every allowed command
    assert "find, git, ls, pwd, rg, wc" in unknown


def test_run_tests_is_named_only_where_it_exists() -> None:
    """Named without being offered, it was called in 4 of 12 real runs (2026-12-24)."""
    assert "run_tests" not in _shell("git", tests=False)[1]
    for tests in (True, False):
        catalog = ToolCatalog()
        register_action_tools(catalog, tests=tests)
        told = " ".join(spec.description for spec in catalog.specs(catalog.names()))
        assert ("run_tests" in told) is tests


class Edit(BaseModel):
    path: str
    text: str


def _editing() -> ToolCatalog:
    catalog = ToolCatalog()
    manifest = ToolManifest(name="edit", description="d", side_effect="local_read")
    catalog.register(RegisteredTool(manifest, Edit, lambda args, context: None))
    return catalog


def test_broken_json_is_named_as_such_and_not_sent_back() -> None:
    with pytest.raises(ToolFailure, match="not valid JSON") as caught:
        _editing().validate("edit", {"_unparsed": '{"path": "SECRET-TEXT'})
    assert "SECRET-TEXT" not in str(caught.value)


def test_a_missing_field_is_named_without_repeating_the_input() -> None:
    with pytest.raises(ToolFailure) as caught:
        _editing().validate("edit", {"text": "x" * 5_000})
    assert str(caught.value) == "Invalid arguments for edit: path: Field required"
