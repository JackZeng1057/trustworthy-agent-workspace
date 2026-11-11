"""`run_controlled_shell`: allowlisted read-only commands in the sandbox (agent.md 5.15).

Registered only when a sandbox can actually run: a tool the model would reach for
and fail on wastes a turn. Offered to workspace tasks next to the file tools.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw_py.adapters.sandbox import Sandbox
from taw_py.domain.execution import RULES, Capabilities, Command, ExecutionDenied
from taw_py.domain.tools import ToolFailure, ToolManifest
from taw_py.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

RUN_SHELL = "run_controlled_shell"
_DESCRIPTION = (
    "Run one read-only command in a sandbox over the workspace (no network, no writes, no shell): "
    f"{', '.join(sorted(RULES))} (git: status, log, diff, show). Paths are relative to the "
    "workspace. Prefer the file tools for reading files; use this for listings, counts, find, "
    "rg and git history."
)


class ShellInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executable: str = Field(min_length=1, max_length=64, description="e.g. git, rg, find, wc")
    args: list[str] = Field(default=[], max_length=128, description="No shell syntax")
    cwd: str = Field(default=".", min_length=1, description="Folder relative to the workspace")


def register_shell_tool(catalog: ToolCatalog, sandbox: Sandbox) -> Capabilities:
    """Register the tool when `sandbox` works here; either way, say what was found."""
    found = sandbox.capabilities()
    if not found.available:
        return found

    def run(args: ShellInput, context: ToolContext) -> Any:
        if context.workspace is None:
            raise ToolFailure("This task has no workspace")
        try:
            command = Command(executable=args.executable, args=tuple(args.args), cwd=args.cwd)
            result = sandbox.run(context.workspace.root, command)
        except ExecutionDenied as error:
            raise ToolFailure(f"Not run: {error}") from error
        except ValueError as error:  # the command's own shape (pydantic)
            raise ToolFailure(f"Not run: {error}") from error
        return result.model_dump(exclude={"backend"})

    manifest = ToolManifest(name=RUN_SHELL, description=_DESCRIPTION, side_effect="local_read")
    catalog.register(RegisteredTool(manifest, ShellInput, run))
    return found
