"""Built-in read-only tools: list and read workspace files, page through Artifacts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw_py.domain.tools import ToolFailure, ToolManifest
from taw_py.tools.catalog import RegisteredTool, ToolCatalog, ToolContext
from taw_py.tools.paging import page

READ_ARTIFACT = "read_artifact"
SEARCH_WORKSPACE = "search_workspace"
SNIPPET_CHARS = 300


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListInput(_Strict):
    pass


class ReadFileInput(_Strict):
    path: str = Field(min_length=1, description="Path relative to the workspace root")
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1, description="Inclusive; omit for the end")


class SearchInput(_Strict):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)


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


def _search(args: SearchInput, context: ToolContext) -> Any:
    if context.searcher is None:
        raise ToolFailure("This task has no search index")
    result = context.searcher.search(args.query, args.top_k)
    return {
        "mode": result.mode,
        "index": {"files": result.files, "chunks": result.chunks,
                  "changed_files": result.changed_files},
        "hits": [
            {"path": hit.chunk.path, "start_line": hit.chunk.start_line,
             "end_line": hit.chunk.end_line, "matched_by": list(hit.matched_by),
             "snippet": hit.chunk.text[:SNIPPET_CHARS]}
            for hit in result.hits
        ],
        "note": "Snippets are partial; read the lines with read_workspace_file before use.",
    }  # fmt: skip


def _read_artifact(args: ReadArtifactInput, context: ToolContext) -> Any:
    artifact = context.artifacts.get_artifact(args.artifact_id)
    if artifact is None or artifact.task_id != context.task_id:
        raise ToolFailure(f"Artifact not found: {args.artifact_id}")
    if args.offset > len(artifact.content):
        raise ToolFailure(f"offset is past the end ({len(artifact.content)} chars)")
    return page(artifact.content, args.offset, {"artifact_id": artifact.id}, ARTIFACT_PAGE_BYTES)


ARTIFACT_PAGE_BYTES = 32_000


_LIST = "List readable text files in the workspace with their sizes."
_READ = (
    "Read a range of lines from a workspace text file. "
    "The result reports total_lines for the whole file."
)
_SEARCH = (
    "Find where a topic is mentioned in the workspace, in any language. Returns "
    "file paths and line ranges, best first; then read those lines."
)
_PAGE = (
    "Read a stored large result one page at a time. When next_offset is not "
    "null, call again with offset set to next_offset."
)


def register_builtin_tools(catalog: ToolCatalog) -> None:
    for manifest, input_model, handler in (
        (ToolManifest(name="list_workspace_files", description=_LIST), ListInput, _list),
        (ToolManifest(name="read_workspace_file", description=_READ), ReadFileInput, _read),
        (ToolManifest(name=SEARCH_WORKSPACE, description=_SEARCH), SearchInput, _search),
        (
            ToolManifest(
                name=READ_ARTIFACT, description=_PAGE, max_result_bytes=ARTIFACT_PAGE_BYTES + 512
            ),
            ReadArtifactInput,
            _read_artifact,
        ),
    ):
        catalog.register(RegisteredTool(manifest, input_model, handler))
