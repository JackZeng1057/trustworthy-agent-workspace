"""Read-only routes behind the page's side panels and pages (design.md 5.5).

Run details, tool and MCP listings, environment facts and the workspace file
browser. Nothing here changes configuration or files: provider keys and MCP
commands are never returned, only whether they are set.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam

from taw import __version__
from taw.adapters.workspace import TEXT_EXTENSIONS, Workspace
from taw.domain.events import Event
from taw.domain.tools import ToolFailure
from taw.i18n import t
from taw.web.conversation_routes import UUID, latest_check, steps_of
from taw.web.helper_view import HelperWatch
from taw.web.usage_view import UsageWatch

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

PREVIEW_BYTES = 256 * 1024
TASK = PathParam(pattern=UUID)


def inspect(events: list[Event], context_limit: int) -> dict[str, Any]:
    """Run details from the event log: model, context share, tools, compaction, timing."""
    contract = events[0].payload.get("contract", {}) if events else {}
    requested = [e for e in events if e.type == "model.requested"]
    completed = [e for e in events if e.type == "model.completed"]
    last_input = completed[-1].payload.get("usage", {}).get("input_tokens", 0) if completed else 0
    compactions = [e for e in events if e.type == "context.compacted"]
    failed = [e for e in events if e.type == "tool.completed" and e.payload.get("failed")]
    return {
        "model": requested[-1].payload.get("model", "") if requested else "",
        "routing": _routing(events),
        "workspace": contract.get("workspace_root"),
        "history_turns": len(contract.get("history", [])),
        "recalled_memories": sum(
            len(e.payload.get("memory_ids", [])) for e in events if e.type == "memory.recalled"
        ),
        "offered_tools": requested[-1].payload.get("tools", []) if requested else [],
        "tools_used": dict(Counter(e.payload.get("name", "") for e in _called(events))),
        "failed_tools": len(failed),
        "context": {
            "last_input_tokens": last_input,
            "limit": context_limit,
            "share": round(last_input / context_limit, 4) if context_limit else 0,
        },
        "compactions": len(compactions),
        "cleared_results": sum(len(e.payload.get("cleared", [])) for e in compactions),
        "seconds": round(events[-1].at - events[0].at, 2) if events and events[0].at else 0,
    }


def _routing(events: list[Event]) -> dict[str, Any] | None:
    """Why this model: the routing decision, without the full candidate list."""
    routed = next((e.payload for e in events if e.type == "model.routed"), None)
    if routed is None:
        return None
    keys = ("selected", "category", "adaptive", "shadow_model", "explanation", "router_version")
    return {**{key: routed.get(key) for key in keys}, "candidates": len(routed["candidates"])}


def _called(events: list[Event]) -> list[Event]:
    return [e for e in events if e.type == "tool.called"]


def _tools(runner: TaskRunner) -> list[dict[str, Any]]:
    catalog = runner.runtime.deps.catalog
    listed = []
    for name in catalog.names():
        manifest = catalog.manifest(name)
        if manifest is None:
            continue
        listed.append(
            {
                "name": name,
                "description": manifest.description,
                "source": "mcp" if name.startswith("mcp_") else "builtin",
                "read_only": manifest.side_effect != "local_write",
            }
        )
    return listed


def _info(runner: TaskRunner, settings: ApiSettings) -> dict[str, Any]:
    deps = runner.runtime.deps
    base_url = getattr(deps.model, "base_url", "")
    return {
        "version": __version__,
        "model": deps.model.model_id,
        "models": runner.runtime.fabric.model_ids(),
        "context_limit": deps.model.context_limit_tokens,
        "provider": {
            "host": urlsplit(base_url).hostname or "",
            "base_url": base_url,
            "https": base_url.startswith("https://"),
        },
        "search": deps.retrieval.mode_label if deps.retrieval else t("off", "关闭"),
        "compaction": deps.compaction is not None,
        "mcp_tools": len(deps.extra_tools),
        "helpers": deps.helpers is not None,
        "workspaces": [str(root) for root in settings.workspaces],
        "token_required": settings.token is not None or runner.runtime.enterprise is not None,
    }


def mount_workbench(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    store = runner.runtime.deps.store

    @app.get("/ui/info", dependencies=guarded)
    def info() -> dict[str, Any]:
        return _info(runner, settings)

    @app.get("/ui/tasks/{task_id}/steps", dependencies=guarded)
    def steps(task_id: str = TASK, after: int = Query(0, ge=0)) -> dict[str, Any]:
        """New steps since `after`, plus the task's current status (one poll, one request)."""
        view = runner.view(task_id)  # read first: a finished view never misses steps
        if view is None:
            raise HTTPException(404, t("Unknown task", "找不到这个任务"))
        events, everything = store.events(task_id, after), store.events(task_id)
        task = view.model_dump()
        if view.status != "running":  # the finished answer's check line (design.md 5.11)
            task["check"] = latest_check(everything)
        return {
            "last": events[-1].sequence if events else after,
            "steps": steps_of(events),
            "task": task,
            "helpers": HelperWatch(store, everything).view(running=view.status == "running"),
            "usage": UsageWatch(runner.runtime.fabric, everything).view(),
        }

    @app.get("/ui/tasks/{task_id}/inspect", dependencies=guarded)
    def details(task_id: str = TASK) -> dict[str, Any]:
        view = runner.view(task_id)
        if view is None:
            raise HTTPException(404, t("Unknown task", "找不到这个任务"))
        events = store.events(task_id)
        limit = UsageWatch(runner.runtime.fabric, events).limit
        return {**view.model_dump(), **inspect(events, limit)}

    @app.get("/ui/tools", dependencies=guarded)
    def tools() -> list[dict[str, Any]]:
        return _tools(runner)

    @app.get("/ui/mcp", dependencies=guarded)
    def mcp() -> dict[str, Any]:
        servers = runner.runtime.mcp.servers if runner.runtime.mcp else {}
        return {"servers": [{"name": name, **summary} for name, summary in servers.items()]}

    mount_files(app, settings, guarded)


def mount_files(app: FastAPI, settings: ApiSettings, guarded: list[Any]) -> None:
    """Browse and preview workspace text files, only under the allowed roots."""

    @app.get("/ui/files", dependencies=guarded)
    def files(workspace: str) -> dict[str, Any]:
        root = Workspace(settings.workspace(workspace))
        return {"root": str(root.root), "files": root.list_files()}

    @app.get("/ui/file", dependencies=guarded)
    def file(workspace: str, path: str = Query(min_length=1, max_length=1_000)) -> dict[str, Any]:
        root = Workspace(settings.workspace(workspace))
        try:
            resolved = root.resolve(path)
        except ToolFailure as error:
            raise HTTPException(404, str(error)) from error
        if resolved.suffix.lower() not in TEXT_EXTENSIONS:
            raise HTTPException(415, t("Only text files can be previewed", "只能预览文本文件"))
        data = resolved.read_bytes()
        return {
            "path": path,
            "bytes": len(data),
            "truncated": len(data) > PREVIEW_BYTES,
            "text": data[:PREVIEW_BYTES].decode("utf-8", errors="replace"),
        }
