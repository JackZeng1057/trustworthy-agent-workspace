"""Wiring shared by the CLI and the API: model, tools, stores, retrieval (agent.md 8.1).

Everything is read from the environment and `~/.taw` (or `TAW_HOME`), so both
entry points behave the same and neither duplicates the assembly.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from taw.actions.service import ActionService
from taw.adapters.action_store import SqliteActionStore
from taw.adapters.attachment_store import AttachmentStore
from taw.adapters.browser_driver import Browser, choose_browser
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
from taw.adapters.sandbox import choose_sandbox
from taw.adapters.skill_store import SqliteSkillStore
from taw.adapters.sqlite_store import SqliteStore
from taw.adapters.test_runner import choose_test_runner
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
from taw.tools.action_tools import register_action_tools
from taw.tools.browser_tool import register_browser_tool
from taw.tools.builtin import register_builtin_tools
from taw.tools.catalog import ToolCatalog
from taw.tools.disclosure import register_more_tools
from taw.tools.mcp_tools import CALL_TIMEOUT_S, McpTools, load_mcp_tools
from taw.tools.memory_tools import register_memory_tools
from taw.tools.shell_tool import register_shell_tool
from taw.tools.skill_tools import register_skill_tools
from taw.tools.table_tool import register_table_tool
from taw.tools.test_tool import register_test_tool


def home_dir() -> Path:
    home = home_path()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home


def compaction_setting() -> CompactionSettings | None:
    """`TAW_CONTEXT_COMPACTION=off|eager`; anything else keeps the safety net (agent.md 5.1)."""
    mode = os.environ.get("TAW_CONTEXT_COMPACTION", "").strip().lower()
    return {"off": None, "eager": EAGER_COMPACTION}.get(mode, DEFAULT_COMPACTION)


def streaming_setting() -> bool:
    """`TAW_STREAM=off` makes the conversation and the page wait for whole answers."""
    return env("STREAM", "").strip().lower() != "off"


def retrieval_setting(home: Path) -> Retrieval | None:
    """`TAW_RETRIEVAL=off|keyword`; by default local models are used when present (agent.md 5.2).

    Models are read from `TAW_MODELS_DIR` (default ~/.taw/models) and never downloaded here.
    `TAW_RERANK=on` adds the reranker: off by default, as it costs seconds per search on a
    CPU for little gain once the model reads the hits itself (agent.md 9.39).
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
    # Settings pages may reload from several requests at once (agent.md 5.13).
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
        """Re-read the provider settings and swap the models in (agent.md 5.13)."""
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
        """Reconnect MCP servers from the config file; their tools are replaced (agent.md 5.13).

        One reload at a time. The old servers are let go in the background, so a call
        already running on one finishes (within its own timeout) rather than being cut."""
        with self._reloading:
            old = self.mcp
            if old:
                self.deps.catalog.unregister(old.names)
                self._closers.remove(old.close)
                threading.Thread(target=old.close, args=(CALL_TIMEOUT_S + 5,), daemon=True,
                                 name="mcp-retire").start()  # fmt: skip
            self.mcp = load_mcp_tools(self.deps.catalog, refuse=_refuse(self.enterprise))
            if self.mcp:
                self._closers.append(self.mcp.close)
            self.deps = replace(self.deps, extra_tools=self.mcp.names if self.mcp else ())

    def close(self) -> None:
        for close in reversed(self._closers):
            close()
        self._closers.clear()


def _catalog() -> tuple[ToolCatalog, Capabilities, Capabilities, Browser]:
    """The built-in tools; shell, tests and browser only where they can run (5.15, 5.16, 5.25)."""
    catalog = ToolCatalog()
    register_builtin_tools(catalog)
    register_action_tools(catalog)
    register_memory_tools(catalog)
    register_skill_tools(catalog)
    register_table_tool(catalog)
    sandbox = register_shell_tool(catalog, choose_sandbox(setting))
    tests = register_test_tool(catalog, choose_test_runner(setting))
    register_more_tools(catalog)  # after every grouped tool, so it names only what exists
    browser = choose_browser(setting)
    register_browser_tool(catalog, browser)
    return catalog, sandbox, tests, browser


def open_runtime(
    home: Path | None = None,
    model: ModelAdapter | None = None,
    more_models: tuple[ModelAdapter, ...] = (),
    stream: bool = False,
) -> Runtime:
    """Build everything a run needs.

    `model` (the default) and `more_models` replace the configured provider (tests, demos).
    `stream`: publish answer text as it is generated, for entry points that show it live.
    """
    home = home or home_dir()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    observations = SqliteObservationStore(home / "taw.sqlite")
    fabric = (from_adapters((model, *more_models), observations) if model
              else from_config(load_provider_config(), observations))  # fmt: skip
    catalog, sandbox, tests, browser = _catalog()
    browser_ledger = SqliteBrowserStore(home / "taw.sqlite")
    enterprise = _enterprise(home)
    mcp: McpTools | None = load_mcp_tools(catalog, refuse=_refuse(enterprise))
    store = SqliteStore(home / "taw.sqlite")
    action_store = SqliteActionStore(home / "taw.sqlite")
    actions = ActionService(action_store)
    memory_store = SqliteMemoryStore(home / "taw.sqlite")
    memory = MemoryService(memory_store)
    skill_store = SqliteSkillStore(home / "taw.sqlite")
    skills = SkillService(skill_store)
    checkpoints = sqlite3.connect(str(home / "checkpoints.sqlite"), check_same_thread=False)
    retrieval = retrieval_setting(home)
    deps = RunDeps(model=fabric.adapter(fabric.default_model), catalog=catalog, store=store,
                   compaction=compaction_setting(), retrieval=retrieval,
                   extra_tools=mcp.names if mcp else (), actions=actions, memory=memory,
                   fabric=fabric, route_location=route_location(),
                   deltas=DeltaHub() if stream and streaming_setting() else None,
                   skills=skills, attachments=AttachmentStore(home / "attachments"),
                   enterprise=enterprise, provider=active() if model is None else "")  # fmt: skip
    conversations = ConversationStore(home / "taw.sqlite")
    closers: list[Any] = [store.close, checkpoints.close, conversations.close, action_store.close,
                          memory_store.close, skill_store.close, observations.close,
                          browser_ledger.close]  # fmt: skip
    closers += [part.close for part in (retrieval, mcp) if part]
    runtime = Runtime(deps=deps, saver=SqliteSaver(checkpoints), conversations=conversations,
                   configured=model is None, actions=actions, memory=memory, fabric=fabric,
                   skills=skills, mcp=mcp, sandbox=sandbox, tests=tests, browser=browser,
                   browser_ledger=browser_ledger, enterprise=enterprise, home=home,
                   _closers=closers)  # fmt: skip
    _add_orchestration(runtime, home)
    if enterprise:
        _govern(runtime, enterprise, home)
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
    runtime._closers.append(enterprise.close)


def _add_orchestration(runtime: Runtime, home: Path) -> None:
    """Workers run on whatever `runtime.deps` is when they start (models may be reloaded)."""
    ledger = SqliteOrchestrationStore(home / "taw.sqlite")
    runtime._closers.append(ledger.close)
    enabled = setting("TAW_MULTI_AGENT_ENABLED").strip().lower() == "true"
    runtime.orchestration = OrchestrationService(Coordinator(enabled), ledger,
                                                 lambda: runtime.deps, runtime.saver)  # fmt: skip
