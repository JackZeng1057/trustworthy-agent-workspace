"""`run_tests`: the person's test command on a copy of the workspace (design.md 5.25).

Registered only when a test command is set and a sandbox can run it. Offered to
workspace tasks that may change files, in the same on-demand group as the shell tool.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw.adapters.test_runner import TestRunner
from taw.domain.execution import Capabilities, ExecutionDenied
from taw.domain.testing import MAX_SCRATCH_FILES, MAX_TARGETS, run_request
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

RUN_TESTS = "run_tests"
_DESCRIPTION = (
    "Run the project's tests on a throwaway copy of the workspace as it is now (approved "
    "changes included), with no network. The command is fixed by the person; you choose "
    "which tests: test modules, files or names as the project's runner takes them (e.g. "
    "tests/test_x.py::test_y for pytest, or a module label for django's runtests.py). "
    "Run the few tests that cover your change, not the whole suite. scratch_files adds new "
    "test files to this run's copy only (never to the workspace, no approval): use one to "
    "reproduce a bug before fixing it and to confirm the fix. Returns the exit code and the "
    "start and end of the output."
)


class TestsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: list[str] = Field(default=[], max_length=MAX_TARGETS,
                               description="Which tests; empty runs the whole suite")  # fmt: skip
    scratch_files: dict[str, str] = Field(
        default={}, max_length=MAX_SCRATCH_FILES,
        description="New file path (relative, in an existing folder) -> its text; this run only",
    )  # fmt: skip


def register_test_tool(catalog: ToolCatalog, runner: TestRunner) -> Capabilities:
    """Register the tool when `runner` works here; either way, say what was found."""
    found = runner.capabilities()
    if not found.available:
        return found

    def run(args: TestsInput, context: ToolContext) -> Any:
        if context.workspace is None:
            raise ToolFailure("This task has no workspace")
        try:
            request = run_request(args.targets, args.scratch_files)
            return runner.run(context.workspace.root, request).model_dump()
        except ExecutionDenied as error:
            raise ToolFailure(f"Not run: {error}") from error
        except OSError as error:  # copying the workspace or starting the sandbox
            raise ToolFailure(f"Not run: {error}") from error

    manifest = ToolManifest(name=RUN_TESTS, description=_DESCRIPTION, side_effect="local_read",
                            idempotent=False, max_result_bytes=24_576)  # fmt: skip
    catalog.register(RegisteredTool(manifest, TestsInput, run))
    return found
