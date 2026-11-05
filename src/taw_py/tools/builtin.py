"""Built-in read-only tools: list and read workspace files, page through Artifacts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw_py.domain.tools import ToolFailure, ToolManifest
from taw_py.tools.catalog import RegisteredTool, ToolCatalog, ToolContext
from taw_py.tools.paging import page

READ_ARTIFACT = "read_artifact"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListInput(_Strict):
    pass


class ReadFileInput(_Strict):
    path: str = Field(min_length=1, description="Path relative to the workspace root")
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1, description="Inclusive; omit for the end")


class ReadArtifactInput(_Strict):
    artifact_id: str = Field(min_length=1)
    offset: int = Field(default=0, ge=0, description="Use next_offset from the previous page")


def _workspace(context: ToolContext) -> Any:
    if context.workspace is None:
        raise ToolFailure("This task has no workspace")
    return context.workspace


def _list(_: ListInput, context: ToolContext) -> Any:
    return {"files": _workspace(context).list_files()}


def _read(args: ReadFileInput, context: ToolContext) -> Any:
    return _workspace(context).read_lines(args.path, args.start_line, args.end_line)


def _read_artifact(args: ReadArtifactInput, context: ToolContext) -> Any:
    artifact = context.artifacts.get_artifact(args.artifact_id)
    if artifact is None or artifact.task_id != context.task_id:
        raise ToolFailure(f"Artifact not found: {args.artifact_id}")
    if args.offset > len(artifact.content):
        raise ToolFailure(f"offset is past the end ({len(artifact.content)} chars)")
    return page(artifact.content, args.offset, {"artifact_id": artifact.id}, ARTIFACT_PAGE_BYTES)


ARTIFACT_PAGE_BYTES = 32_000


def register_builtin_tools(catalog: ToolCatalog) -> None:
    catalog.register(
        RegisteredTool(
            ToolManifest(
                name="list_workspace_files",
                description="List readable text files in the workspace with their sizes.",
            ),
            ListInput,
            _list,
        )
    )
    catalog.register(
        RegisteredTool(
            ToolManifest(
                name="read_workspace_file",
                description=(
                    "Read a range of lines from a workspace text file. "
                    "The result reports total_lines for the whole file."
                ),
            ),
            ReadFileInput,
            _read,
        )
    )
    catalog.register(
        RegisteredTool(
            ToolManifest(
                name=READ_ARTIFACT,
                description=(
                    "Read a stored large result one page at a time. When next_offset is not "
                    "null, call again with offset set to next_offset."
                ),
                max_result_bytes=ARTIFACT_PAGE_BYTES + 512,
            ),
            ReadArtifactInput,
            _read_artifact,
        )
    )
