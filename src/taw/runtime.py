"""Wiring shared by the CLI and the API: model, tools, stores, retrieval (design.md 8.1).

Everything is read from the environment and `~/.taw` (or `TAW_HOME`), so both
entry points behave the same and neither duplicates the assembly.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from langgraph.checkpoint.sqlite import SqliteSaver

from taw.actions.service import ActionService
from taw.adapters.action_store import SqliteActionStore
from taw.adapters.attachment_store import AttachmentStore
from taw.adapters.browser_driver import Browser
from taw.adapters.browser_store import SqliteBrowserStore
from taw.adapters.config import load_provider_config, setting
from taw.adapters.conversations import ConversationStore
from taw.adapters.delta_hub import DeltaHub
from taw.adapters.enterprise_file import load_enterprise
from taw.adapters.enterprise_store import SqliteDecisionStore
from taw.adapters.fastembed_models import MODELS_DIR, load_local_models
from taw.adapters.industry_store import IndustryStore
from taw.adapters.memory_store import SqliteMemoryStore
from taw.adapters.observation_store import SqliteObservationStore
from taw.adapters.orchestration_store import SqliteOrchestrationStore
from taw.adapters.provider_file import restore_overlay, snapshot_overlay
from taw.adapters.provider_profiles import active
from taw.adapters.skill_store import SqliteSkillStore
from taw.adapters.sqlite_db import open_sqlite
from taw.adapters.sqlite_store import SqliteStore
from taw.adapters.task_leases import TaskLeases
from taw.domain.context import DEFAULT_COMPACTION, EAGER_COMPACTION, CompactionSettings
from taw.domain.events import ModelAdapter
from taw.domain.execution import Capabilities
from taw.domain.orchestration import Coordinator
from taw.enterprise.packs import IndustryPacks
from taw.enterprise.service import Enterprise
from taw.enterprise.teams import EnterpriseTeams
from taw.env import env, home_path
from taw.harness.state import RunDeps
from taw.memory.service import MemoryService
from taw.models.fabric import ModelFabric
from taw.models.setup import from_adapters, from_config, route_location
from taw.orchestration.service import OrchestrationService
from taw.retrieval.service import Retrieval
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


def home_dir() -> Path:
    home = home_path()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home


def compaction_setting() -> CompactionSettings | None:
    """`TAW_CONTEXT_COMPACTION=off|eager`; anything else keeps the safety net (design.md 5.1)."""
    mode = os.environ.get("TAW_CONTEXT_COMPACTION", "").strip().lower()
    return {"off": None, "eager": EAGER_COMPACTION}.get(mode, DEFAULT_COMPACTION)


def streaming_setting() -> bool:
    """`TAW_STREAM=off` makes the conversation and the page wait for whole answers."""
    return env("STREAM", "").strip().lower() != "off"


def retrieval_setting(home: Path) -> Retrieval | None:
    """`TAW_RETRIEVAL=off|keyword`; by default local models are used when present (design.md 5.2).

    Models are read from `TAW_MODELS_DIR` (default ~/.taw/models) and never downloaded here.
    `TAW_RERANK=on` adds the reranker: off by default, as it costs seconds per search on a
    CPU for little gain once the model reads the hits itself (design.md 9.39).
    """
    mode = os.environ.get("TAW_RETRIEVAL", "").strip().lower()
    if mode == "off":
        return None
    if mode == "keyword":
        return Retrieval(home / "index")
    models_dir = Path(os.environ.get("TAW_MODELS_DIR", MODELS_DIR))
    rerank = env("RERANK", "off").strip().lower() == "on"
    embedder, reranker, note = load_local_models(models_dir, rerank=rerank)
    if embedder is None or (rerank and reranker is None):
        print(f"[retrieval: keyword only; {note}]", file=sys.stderr)
    return Retrieval(home / "index", embedder, reranker)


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
                threading.Thread(target=old.close, args=(CALL_TIMEOUT_S + 5,), daemon=True,
                                 name="mcp-retire").start()  # fmt: skip
            self.mcp = load_mcp_tools(self.deps.catalog, refuse=_refuse(self.enterprise))
            if self.mcp:
                self._closers.append(self.mcp.close)
            self.deps = replace(self.deps, extra_tools=self.mcp.names if self.mcp else (),
                                extra_groups=self.mcp.groups if self.mcp else {})  # fmt: skip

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
    db = home / "taw.sqlite"
    closers: list[Any] = []
    try:
        observations = _track(closers, SqliteObservationStore(db))
        fabric = (from_adapters((model, *more_models), observations) if model
                  else from_config(load_provider_config(), observations))  # fmt: skip
        catalog, sandbox, tests, browser = build_catalog(setting)
        browser_ledger = _track(closers, SqliteBrowserStore(db))
        enterprise = _track(closers, _enterprise(home))
        mcp = _track(closers, load_mcp_tools(catalog, refuse=_refuse(enterprise)))
        store = _track(closers, SqliteStore(db))
        leases = _track(closers, TaskLeases(db))
        actions = ActionService(_track(closers, SqliteActionStore(db)))
        memory = MemoryService(_track(closers, SqliteMemoryStore(db)))
        skills = SkillService(_track(closers, SqliteSkillStore(db)))
        checkpoints = _track(closers, open_sqlite(home / "checkpoints.sqlite"))
        retrieval = _track(closers, retrieval_setting(home))
        deps = RunDeps(
            model=fabric.adapter(fabric.default_model), catalog=catalog, store=store,
            compaction=compaction_setting(), retrieval=retrieval,
            extra_tools=mcp.names if mcp else (), extra_groups=mcp.groups if mcp else {},
            actions=actions, memory=memory,
            fabric=fabric, route_location=route_location(),
            deltas=DeltaHub() if stream and streaming_setting() else None, leases=leases,
            skills=skills, attachments=AttachmentStore(home / "attachments"),
            enterprise=enterprise, provider=active() if model is None else "",
        )  # fmt: skip
        conversations = _track(closers, ConversationStore(db))
        runtime = Runtime(
            deps=deps, saver=SqliteSaver(checkpoints), conversations=conversations,
            configured=model is None, actions=actions, memory=memory, fabric=fabric,
            skills=skills, mcp=mcp, sandbox=sandbox, tests=tests, browser=browser,
            browser_ledger=browser_ledger, enterprise=enterprise, home=home, _closers=closers,
        )  # fmt: skip
        _add_orchestration(runtime, home)
        if enterprise:
            _govern(runtime, enterprise, home)
    except BaseException:
        _close_all(closers)
        raise
    return runtime


def _enterprise(home: Path) -> Enterprise | None:
    """The enterprise gate when `enterprise.json` exists; a bad file stops here (5.22.1)."""
    file = load_enterprise(home)
    return Enterprise(file, SqliteDecisionStore(home / "taw.sqlite")) if file else None


def _refuse(enterprise: Enterprise | None) -> Callable[[str, dict[str, Any]], str] | None:
    return enterprise.mcp_problem if enterprise else None


def _govern(runtime: Runtime, enterprise: Enterprise, home: Path) -> None:
    """Point every choke point at the gate: services, packs, MCP tool owners."""
    runtime.actions.authorize = runtime.memory.authorize = enterprise.authorize
    runtime.skills.authorize = enterprise.authorize
    runtime.memory.teams = EnterpriseTeams(enterprise)
    # Read through each time: the file may change while the program runs.
    runtime.skills.pack_allowed = lambda pack: enterprise.config.policy.pack_allowed(pack)  # noqa: PLW0108
    packs = IndustryPacks(enterprise, IndustryStore(home), runtime.skills)
    runtime.skills.extra_packs, runtime.skills.may_use = packs.in_force, packs.may_use
    runtime.industry = packs
    enterprise.mcp_server = lambda name: runtime.mcp.owners.get(name) if runtime.mcp else None


def _add_orchestration(runtime: Runtime, home: Path) -> None:
    """Workers run on whatever `runtime.deps` is when they start (models may be reloaded)."""
    ledger = SqliteOrchestrationStore(home / "taw.sqlite")
    runtime._closers.append(ledger.close)
    enabled = setting("TAW_MULTI_AGENT_ENABLED").strip().lower() == "true"
    runtime.orchestration = OrchestrationService(Coordinator(enabled), ledger,
                                                 lambda: runtime.deps, runtime.saver)  # fmt: skip
