"""Built-in read-only tools: list, read, search and count in workspace files; page Artifacts."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext
from taw.tools.paging import page

READ_ARTIFACT = "read_artifact"
SEARCH_WORKSPACE = "search_workspace"
COUNT_LINES = "count_lines"
SNIPPET_CHARS = 120


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListInput(_Strict):
    path: str = Field(default="", description="A directory")


class ReadFileInput(_Strict):
    path: str = Field(min_length=1, description="Relative to the workspace root")
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1, description="Inclusive; omit for the end")


class CountInput(_Strict):
    path: str = Field(min_length=1, description="A file or directory")
    contains: str = Field(min_length=1, max_length=200, description="Literal, not a regex")
    ignore_case: bool = False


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


LIST_LIMIT = 200


def _list(args: ListInput, context: ToolContext) -> Any:
    """All files when there are few; past LIST_LIMIT, the directories with their file counts
    (agent.md 9.40: listing django's 2,000 files cost about 10k uncached tokens a time)."""
    workspace = _workspace(context)
    files = workspace.files_under(args.path)
    if args.path and not files:
        raise ToolFailure(f"No text files under {args.path}")
    if len(files) <= LIST_LIMIT:
        return {"files": files}
    prefix = workspace.relative_dir(args.path)
    depth = len(prefix.split("/")) if prefix else 0
    folders: dict[str, int] = {}
    direct = []
    for item in files:
        parts = str(item["path"]).split("/")
        if len(parts) == depth + 1:
            direct.append(item)
        else:
            name = "/".join(parts[: depth + 1])
            folders[name] = folders.get(name, 0) + 1
    note = "Too many files to list; give path to list a directory."
    return {"directories": [{"path": k, "files": v} for k, v in folders.items()],
            "files": direct, "note": note}  # fmt: skip


def _read(args: ReadFileInput, context: ToolContext) -> Any:
    return _workspace(context).read_lines(args.path, args.start_line, args.end_line)


def _count(args: CountInput, context: ToolContext) -> Any:
    workspace = _workspace(context)
    if workspace.is_dir(args.path):
        return workspace.count_under(args.path, args.contains, args.ignore_case)
    return workspace.count_lines(args.path, args.contains, args.ignore_case)


def _search(args: SearchInput, context: ToolContext) -> Any:
    """Each hit's range plus its one line most like the query (agent.md 9.40): the
    chunk's opening 300 characters were most of a search's ~710 tokens and seldom
    the part that matched; the model reads the range anyway."""
    if context.searcher is None:
        raise ToolFailure("This task has no search index")
    result = context.searcher.search(args.query, args.top_k)
    terms = set(re.findall(r"[a-z0-9_]{2,}|[^\x00-\x7f]", args.query.lower()))
    hits = []
    for hit in result.hits:
        number, text = _best_line(hit.chunk.text, terms)
        hits.append({"path": hit.chunk.path, "start_line": hit.chunk.start_line,
                     "end_line": hit.chunk.end_line, "line": hit.chunk.start_line + number,
                     "text": text})  # fmt: skip
    return {"mode": result.mode, "hits": hits}


def _best_line(chunk: str, terms: set[str]) -> tuple[int, str]:
    """(offset in the chunk, text) of the line sharing the most query terms; first wins."""
    lines = chunk.splitlines() or [""]
    scores = [sum(term in line.lower() for term in terms) for line in lines]
    best = scores.index(max(scores))
    return best, lines[best].strip()[:SNIPPET_CHARS]


def _read_artifact(args: ReadArtifactInput, context: ToolContext) -> Any:
    artifact = context.artifacts.get_artifact(args.artifact_id)
    if artifact is None or artifact.task_id != context.task_id:
        raise ToolFailure(f"Artifact not found: {args.artifact_id}")
    if args.offset > len(artifact.content):
        raise ToolFailure(f"offset is past the end ({len(artifact.content)} chars)")
    return page(artifact.content, args.offset, {"artifact_id": artifact.id}, ARTIFACT_PAGE_BYTES)


ARTIFACT_PAGE_BYTES = 32_000


_LIST = "Text files with sizes, or directories when there are many."
_READ = "Read lines of a text file; includes total_lines."
_SEARCH = (
    "Find where a topic appears in the workspace, any language: line ranges and the best line."
)
_COUNT = "Lines holding a literal text, with line numbers: exact, unlike reading."
_PAGE = "Page a stored large result: repeat with offset=next_offset until null."


def register_builtin_tools(catalog: ToolCatalog) -> None:
    for manifest, input_model, handler in (
        (ToolManifest(name="list_workspace_files", description=_LIST), ListInput, _list),
        (ToolManifest(name="read_workspace_file", description=_READ), ReadFileInput, _read),
        (ToolManifest(name=SEARCH_WORKSPACE, description=_SEARCH), SearchInput, _search),
        (ToolManifest(name=COUNT_LINES, description=_COUNT), CountInput, _count),
        (
            ToolManifest(
                name=READ_ARTIFACT, description=_PAGE, max_result_bytes=ARTIFACT_PAGE_BYTES + 512
            ),
            ReadArtifactInput,
            _read_artifact,
        ),
    ):
        catalog.register(RegisteredTool(manifest, input_model, handler))
