"""MCP client: tools from user-configured MCP servers join the Tool Catalog (design.md 5.3).

Servers come only from the user's config file (`~/.taw/mcp.json` or
`TAW_MCP_CONFIG`), never from task input. Each runs as a stdio subprocess
that inherits only the SDK's minimal environment (PATH, HOME...), so provider
keys are not passed on. Tools are treated as having side effects (no duplicate
blocking, never collapsed by the context safety net) unless the server is marked
`read_only` in the config; such a tool is not offered to observe tasks, and each call
waits for a person's approval before it runs (harness/call_step.py). Their results
are untrusted data like any other.

The MCP SDK is async; the catalog is sync. One background event loop owns every
connection, and each server is served by a single long-lived coroutine, because
the SDK's task groups must be entered and exited in the same task.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from taw.adapters.mcp_config import config_path as mcp_config_path
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext
from taw.tools.disclosure import mcp_groups

START_TIMEOUT_S = 30.0
CALL_TIMEOUT_S = 60.0


class McpArgs(BaseModel):
    """Arguments pass through; the server's JSON Schema is checked in the handler."""

    model_config = ConfigDict(extra="allow")


def tool_name(server: str, tool: str) -> str:
    raw = re.sub(r"[^a-z0-9_]", "_", f"mcp_{server}_{tool}".lower())
    return raw[:64]


class McpTools:
    def __init__(self) -> None:
        self.names: tuple[str, ...] = ()
        # Server -> its tools, for servers held back behind `more_tools` (design.md 9.39).
        self.groups: dict[str, tuple[str, ...]] = {}
        # Registered tool name -> the server it belongs to (enterprise checks, 5.22.1).
        self.owners: dict[str, str] = {}
        # For people: server -> command name, read_only, tool names (never args or env).
        self.servers: dict[str, dict[str, Any]] = {}
        self._loop = asyncio.new_event_loop()
        self._queues: dict[str, asyncio.Queue[Any]] = {}
        self._tasks: list[Future[Any]] = []
        threading.Thread(target=self._loop.run_forever, daemon=True, name="mcp").start()

    def connect(self, server: str, params: Any) -> list[Any]:
        """Start `server` and return its tools; its connection lives until `close()`."""
        ready: Future[list[Any]] = Future()
        self._tasks.append(
            asyncio.run_coroutine_threadsafe(self._serve(server, params, ready), self._loop)
        )
        return ready.result(timeout=START_TIMEOUT_S)

    async def _serve(self, server: str, params: Any, ready: Future[list[Any]]) -> None:
        from mcp import Client  # noqa: PLC0415  (optional extra)
        from mcp.client.stdio import stdio_client  # noqa: PLC0415

        queue: asyncio.Queue[Any] = asyncio.Queue()
        try:
            # The SDK's default `errlog` is whatever sys.stderr was when it was first imported,
            # which may since have been closed; hand it today's.
            async with Client(stdio_client(params, errlog=sys.stderr)) as client:
                ready.set_result(list((await client.list_tools()).tools))
                self._queues[server] = queue
                while (job := await queue.get()) is not None:
                    name, arguments, done, check_lease = job
                    if not done.set_running_or_notify_cancel():  # the caller gave up waiting
                        continue
                    try:
                        if check_lease:
                            check_lease()
                        done.set_result(await client.call_tool(name, arguments))
                    except Exception as error:  # reported to the caller, the loop keeps serving
                        done.set_exception(error)
        except Exception as error:
            if not ready.done():
                ready.set_exception(_innermost(error))

    def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        check_lease: Callable[[], None] | None = None,
    ) -> Any:
        queue = self._queues.get(server)
        if queue is None:
            raise ToolFailure(f"MCP server {server} is not connected")
        done: Future[Any] = Future()
        self._loop.call_soon_threadsafe(queue.put_nowait, (tool, arguments, done, check_lease))
        try:
            return done.result(timeout=CALL_TIMEOUT_S)
        except TimeoutError as error:
            # Still queued: it never runs. Already sent: the server may yet carry it out.
            outcome = (
                "it was not run"
                if done.cancel()
                else "it was already sent and may still take effect"
            )
            raise ToolFailure(
                f"MCP tool {tool} timed out after {CALL_TIMEOUT_S:.0f}s; {outcome}"
            ) from error

    def close(self, wait_s: float = 10.0) -> None:
        """Stop every server once the calls already sent to it are done, waiting `wait_s`."""
        for queue in self._queues.values():
            self._loop.call_soon_threadsafe(queue.put_nowait, None)
        deadline = time.monotonic() + wait_s
        for task in self._tasks:
            with contextlib.suppress(Exception):  # shutting down: nothing left to report to
                task.result(timeout=max(0.0, deadline - time.monotonic()))
        self._loop.call_soon_threadsafe(self._loop.stop)


def _innermost(error: BaseException) -> BaseException:
    """The SDK wraps a server that would not start in task groups; people need the cause."""
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return error


def _handler(mcp: McpTools, server: str, tool: Any) -> Any:
    schema = tool.input_schema

    def run(args: McpArgs, context: ToolContext) -> Any:
        import jsonschema  # noqa: PLC0415  (comes with the mcp extra)

        arguments = args.model_dump()
        try:
            jsonschema.validate(arguments, schema)
        except jsonschema.ValidationError as error:
            raise ToolFailure(f"Invalid arguments for {tool.name}: {error.message}") from error
        result = mcp.call(server, tool.name, arguments, check_lease=context.check_lease)
        text = "\n".join(
            getattr(block, "text", f"[{getattr(block, 'type', 'non-text')} content omitted]")
            for block in result.content
        )
        if result.is_error:
            raise ToolFailure(f"MCP tool {tool.name} failed: {text[:2_000]}")
        return {
            "server": server,
            "tool": tool.name,
            "content": text,
            "structured": result.structured_content,
        }

    return run


def load_mcp_tools(
    catalog: ToolCatalog,
    config_path: Path | None = None,
    refuse: Callable[[str, dict[str, Any]], str] | None = None,
) -> McpTools | None:
    """Connect every configured server and register its tools; None when nothing is configured.

    `refuse(server, spec)` names why a server must not start, '' when it may (5.22.1).
    Servers with many tools are then held back behind `more_tools` (design.md 9.39).
    """
    mcp = _connect_all(catalog, config_path, refuse)
    if mcp is not None:
        mcp.groups = mcp_groups(catalog, mcp.owners)
    return mcp


def _connect_all(
    catalog: ToolCatalog,
    config_path: Path | None,
    refuse: Callable[[str, dict[str, Any]], str] | None,
) -> McpTools | None:
    path = config_path or mcp_config_path()
    if not path.is_file():
        return None
    try:
        from mcp import StdioServerParameters  # noqa: PLC0415  (optional extra)
    except ImportError:
        print("[mcp: config found but the `mcp` extra is not installed]", file=sys.stderr)
        return None
    servers: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")).get("servers", {})
    mcp = McpTools()
    names: list[str] = []
    for server, spec in servers.items():
        params = StdioServerParameters(
            command=spec["command"],
            args=spec.get("args", []),
            env=spec.get("env"),
            cwd=spec.get("cwd"),
        )
        read_only = bool(spec.get("read_only", False))
        summary: dict[str, Any] = {"command": Path(spec["command"]).name, "read_only": read_only}
        if refuse and (problem := refuse(server, spec)):
            mcp.servers[server] = {**summary, "tools": [], "error": f"not started: {problem}"}
            continue
        try:
            tools = mcp.connect(server, params)
        except Exception as error:  # one broken server must not take the others down
            mcp.servers[server] = {**summary, "tools": [], "error": str(error)[:300] or "failed"}
            continue
        mcp.servers[server] = {**summary, "tools": [tool.name for tool in tools]}
        names += _register(catalog, mcp, server, tools, read_only)
    mcp.names = tuple(names)
    return mcp


def _register(
    catalog: ToolCatalog, mcp: McpTools, server: str, tools: list[Any], read_only: bool
) -> list[str]:
    """One server's tools in the catalog: a server not marked read-only writes, so its
    calls wait for approval."""
    names = []
    for tool in tools:
        manifest = ToolManifest(
            name=tool_name(server, tool.name),
            description=f"[MCP {server}] {tool.description or tool.name}"[:2_000],
            side_effect="network_read" if read_only else "local_write",
            idempotent=read_only,
            requires_approval=not read_only,
        )
        catalog.register(
            RegisteredTool(
                manifest, McpArgs, _handler(mcp, server, tool), parameters=tool.input_schema
            )
        )
        names.append(manifest.name)
        mcp.owners[manifest.name] = server
    return names
