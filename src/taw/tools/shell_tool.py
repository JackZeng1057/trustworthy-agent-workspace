"""`run_controlled_shell`: allowlisted read-only commands in the sandbox (design.md 5.15).

Registered only when a sandbox can actually run: a tool the model would reach for
and fail on wastes a turn. Offered to workspace tasks next to the file tools.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw.adapters.sandbox import Sandbox
from taw.domain.execution import RULES, Capabilities, Command, ExecutionDenied
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

RUN_SHELL = "run_controlled_shell"


def _description(commands: tuple[str, ...], tests: bool) -> str:
    """Names only what runs here, and what never does: each wrong guess costs a model call."""
    code = "; run_tests does that" if tests else ""
    return (
        "Run one read-only command in a sandbox over the workspace (no network, no writes, no "
        f"shell). Only these exist: {', '.join(commands)} (git: status, log, diff, show). It "
        f"cannot run python, pytest, node or the project's code{code}. "
        "Paths are relative to the workspace. Read and search files with the file tools; "
        "use this for listings, counts and git history."
    )


class ShellInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executable: str = Field(min_length=1, max_length=64, description="One named above")
    args: list[str] = Field(default=[], max_length=128, description="No shell syntax")
    cwd: str = Field(default=".", min_length=1, description="Folder relative to the workspace")


def register_shell_tool(
    catalog: ToolCatalog, sandbox: Sandbox, *, tests: bool = False
) -> Capabilities:
    """Register the tool when `sandbox` works here; either way, say what was found."""
    found = sandbox.capabilities()
    if not found.available:
        return found
    commands = found.commands or tuple(sorted(RULES))

    def run(args: ShellInput, context: ToolContext) -> Any:
        if context.workspace is None:
            raise ToolFailure("This task has no workspace")
        if args.executable not in commands:
            allowed = ", ".join(commands)
            raise ToolFailure(f"Not run: {args.executable} is not allowed; allowed: {allowed}")
        try:
            command = Command(executable=args.executable, args=tuple(args.args), cwd=args.cwd)
            result = sandbox.run(context.workspace.root, command)
        except ExecutionDenied as error:
            raise ToolFailure(f"Not run: {error}") from error
        except ValueError as error:  # the command's own shape (pydantic)
            raise ToolFailure(f"Not run: {error}") from error
        return result.model_dump(exclude={"backend"})

    text = _description(commands, tests)
    manifest = ToolManifest(name=RUN_SHELL, description=text, side_effect="local_read")
    catalog.register(RegisteredTool(manifest, ShellInput, run))
    return found
