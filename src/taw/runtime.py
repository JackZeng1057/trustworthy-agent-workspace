"""Wiring shared by the CLI and the API: model, tools, stores, retrieval (design.md 8.1).

Everything is read from the environment and `~/.taw` (or `TAW_HOME`), so both
entry points behave the same and neither duplicates the assembly.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from langgraph.checkpoint.sqlite import SqliteSaver

from taw.actions.service import ActionService
from taw.adapters.action_store import SqliteActionStore
from taw.adapters.browser_driver import Browser
from taw.adapters.browser_store import SqliteBrowserStore
from taw.adapters.config import load_provider_config, setting
from taw.adapters.conversations import ConversationStore
from taw.adapters.memory_store import SqliteMemoryStore
from taw.adapters.observation_store import SqliteObservationStore
from taw.adapters.provider_file import restore_overlay, snapshot_overlay
from taw.adapters.provider_profiles import active
from taw.adapters.skill_store import SqliteSkillStore
from taw.adapters.sqlite_db import open_sqlite
from taw.domain.events import ModelAdapter
from taw.domain.execution import Capabilities
from taw.enterprise.packs import IndustryPacks
from taw.enterprise.service import Enterprise
from taw.harness.state import RunDeps
from taw.memory.service import MemoryService
from taw.models.fabric import ModelFabric
from taw.models.setup import from_config
from taw.orchestration.service import OrchestrationService
from taw.runtime_parts import (
    add_orchestration,
    enterprise_gate,
    govern,
    mcp_refusal,
    models_for,
    run_deps,
)
from taw.runtime_settings import (
    home_dir,
)
from taw.skills.service import SkillService
from taw.tools.mcp_tools import CALL_TIMEOUT_S, McpTools, load_mcp_tools
from taw.tools.setup import build_catalog

_log = logging.getLogger(__name__)


class _Closable(Protocol):
    def close(self) -> Any: ...


def _close_all(closers: list[Any]) -> None:
    for close in reversed(closers):
        try:
            close()
        except Exception:
            _log.exception("Failed while closing runtime resource")
    closers.clear()


def _track[T: _Closable | None](closers: list[Any], resource: T) -> T:
    if resource is not None:
        closers.append(resource.close)
    return resource


@dataclass
class Runtime:
    deps: RunDeps
    saver: SqliteSaver
    conversations: ConversationStore
    actions: ActionService
    memory: MemoryService
    fabric: ModelFabric
    skills: SkillService
    mcp: McpTools | None = None
    # What `run_controlled_shell` runs in; unavailable means the tool is not offered (5.15).
    sandbox: Capabilities | None = None
    # What `run_tests` runs in; unavailable means it is not offered (5.25).
    tests: Capabilities | None = None
    # The controlled browser and its run ledger; `inspect_web_page` only when ready (5.16).
    browser: Browser = field(default_factory=lambda: Browser(None, None, "not configured"))
    browser_ledger: SqliteBrowserStore | None = None
    # Bounded multi-agent runs; refused unless TAW_MULTI_AGENT_ENABLED=true (5.17).
    orchestration: OrchestrationService | None = None
    # Roles, per-person tokens and the organization policy; None when off (5.22.1).
    enterprise: Enterprise | None = None
    # The data folder (`taw.sqlite` and friends); the audit export reads it (5.22.2).
    home: Path | None = None
    # Registered industry packs and which are in force; None when enterprise is off (5.22.4).
    industry: IndustryPacks | None = None
    _closers: list[Any] = field(default_factory=list)
    # Settings pages may reload from several requests at once (design.md 5.13).
    _reloading: threading.Lock = field(default_factory=threading.Lock, repr=False)

    # Whether models come from the provider settings (False: adapters handed in, e.g. tests).
    configured: bool = True

    @property
    def actor(self) -> str:
        """Who the terminal acts as: the enterprise file's `local_member`, or the person here."""
        return self.enterprise.local_actor if self.enterprise else "user:terminal"

    @property
    def principal(self) -> str | None:
        """Who tasks started here belong to: the terminal's member, or nobody when off."""
        return self.enterprise.local_actor if self.enterprise else None

    def reload_models(self) -> None:
        """Re-read the provider settings and swap the models in (design.md 5.13)."""
        if not self.configured:
            raise ValueError("This server runs on models handed in by code, not on settings")
        with self._reloading:
            self._reload_models_locked()

    def swap_provider(self, write: Callable[[], Any]) -> Any:
        """Write provider settings and reload under one lock; roll back provider.env on error."""
        if not self.configured:
            raise ValueError("This server runs on models handed in by code, not on settings")
        with self._reloading:
            saved = snapshot_overlay()
            result = write()
            try:
                self._reload_models_locked()
            except Exception:
                restore_overlay(saved)
                raise
            return result

    def _reload_models_locked(self) -> None:
        # A new fabric, never the old one changed in place: tasks already running hold the
        # old one in their deps, so their remaining turns stay on the provider they began on.
        fabric = from_config(load_provider_config(), self.fabric.store)
        model = fabric.adapter(fabric.default_model)
        self.fabric = fabric
        self.deps = replace(self.deps, model=model, fabric=fabric, provider=active())

    def reload_mcp(self) -> None:
        """Reconnect MCP servers from the config file; their tools are replaced (design.md 5.13).

        One reload at a time. The old servers are let go in the background, so a call
        already running on one finishes (within its own timeout) rather than being cut."""
        with self._reloading:
            old = self.mcp
            if old:
                # Tools out of the catalog first: while they are still callable, the
                # enterprise gate must still see their owner, or it waves them through.
                self.deps.catalog.unregister(old.names)
                self.mcp = None
                if old.close in self._closers:
                    self._closers.remove(old.close)
                self.deps = replace(self.deps, extra_tools=(), extra_groups={})
                threading.Thread(
                    target=old.close, args=(CALL_TIMEOUT_S + 5,), daemon=True, name="mcp-retire"
                ).start()
            self.mcp = load_mcp_tools(self.deps.catalog, refuse=mcp_refusal(self.enterprise))
            if self.mcp:
                self._closers.append(self.mcp.close)
            self.deps = replace(
                self.deps,
                extra_tools=self.mcp.names if self.mcp else (),
                extra_groups=self.mcp.groups if self.mcp else {},
            )

    def close(self) -> None:
        _close_all(self._closers)


def open_runtime(
    home: Path | None = None,
    model: ModelAdapter | None = None,
    more_models: tuple[ModelAdapter, ...] = (),
    stream: bool = False,
) -> Runtime:
    """Build everything a run needs (`model`/`more_models` override config for tests/demos)."""
    home = home or home_dir()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    closers: list[Any] = []
    try:
        runtime = _assemble(home, closers, model, more_models, stream)
        add_orchestration(runtime, home)
        if runtime.enterprise:
            govern(runtime, runtime.enterprise, home)
    except BaseException:
        _close_all(closers)
        raise
    return runtime


def _assemble(
    home: Path,
    closers: list[Any],
    model: ModelAdapter | None,
    more_models: tuple[ModelAdapter, ...],
    stream: bool,
) -> Runtime:
    """The stores, services and tools, each closed with the runtime (or at once on failure)."""
    db = home / "taw.sqlite"
    observations = _track(closers, SqliteObservationStore(db))
    fabric = models_for(observations, model, more_models)
    catalog, sandbox, tests, browser = build_catalog(setting)
    enterprise = _track(closers, enterprise_gate(home))
    mcp = _track(closers, load_mcp_tools(catalog, refuse=mcp_refusal(enterprise)))
    actions = ActionService(_track(closers, SqliteActionStore(db)))
    memory = MemoryService(_track(closers, SqliteMemoryStore(db)))
    skills = SkillService(_track(closers, SqliteSkillStore(db)))
    deps = run_deps(
        home,
        closers,
        fabric=fabric,
        catalog=catalog,
        mcp=mcp,
        actions=actions,
        memory=memory,
        skills=skills,
        enterprise=enterprise,
        configured=model is None,
        stream=stream,
    )
    return Runtime(
        deps=deps,
        saver=SqliteSaver(_track(closers, open_sqlite(home / "checkpoints.sqlite"))),
        conversations=_track(closers, ConversationStore(db)),
        configured=model is None,
        actions=actions,
        memory=memory,
        fabric=fabric,
        skills=skills,
        mcp=mcp,
        sandbox=sandbox,
        tests=tests,
        browser=browser,
        browser_ledger=_track(closers, SqliteBrowserStore(db)),
        enterprise=enterprise,
        home=home,
        _closers=closers,
    )
