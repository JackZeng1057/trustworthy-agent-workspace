"""Wiring shared by the CLI and the API: model, tools, stores, retrieval (agent.md 8.1).

Everything is read from the environment and `~/.taw-py` (or `TAW_PY_HOME`), so both
entry points behave the same and neither duplicates the assembly.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from taw_py.actions.service import ActionService
from taw_py.adapters.action_store import SqliteActionStore
from taw_py.adapters.attachment_store import AttachmentStore
from taw_py.adapters.browser_driver import Browser, choose_browser
from taw_py.adapters.browser_store import SqliteBrowserStore
from taw_py.adapters.config import load_provider_config, setting
from taw_py.adapters.conversations import ConversationStore
from taw_py.adapters.delta_hub import DeltaHub
from taw_py.adapters.enterprise_file import load_enterprise
from taw_py.adapters.enterprise_store import SqliteDecisionStore
from taw_py.adapters.fastembed_models import MODELS_DIR, load_local_models
from taw_py.adapters.industry_store import IndustryStore
from taw_py.adapters.memory_store import SqliteMemoryStore
from taw_py.adapters.observation_store import SqliteObservationStore
from taw_py.adapters.orchestration_store import SqliteOrchestrationStore
from taw_py.adapters.sandbox import choose_sandbox
from taw_py.adapters.skill_store import SqliteSkillStore
from taw_py.adapters.sqlite_store import SqliteStore
from taw_py.domain.context import DEFAULT_COMPACTION, EAGER_COMPACTION, CompactionSettings
from taw_py.domain.events import ModelAdapter
from taw_py.domain.execution import Capabilities
from taw_py.domain.orchestration import Coordinator
from taw_py.enterprise.packs import IndustryPacks
from taw_py.enterprise.service import Enterprise
from taw_py.enterprise.teams import EnterpriseTeams
from taw_py.harness.state import RunDeps
from taw_py.memory.service import MemoryService
from taw_py.models.fabric import ModelFabric
from taw_py.models.setup import from_adapters, from_config, route_location
from taw_py.orchestration.service import OrchestrationService
from taw_py.retrieval.service import Retrieval
from taw_py.skills.service import SkillService
from taw_py.tools.action_tools import register_action_tools
from taw_py.tools.browser_tool import register_browser_tool
from taw_py.tools.builtin import register_builtin_tools
from taw_py.tools.catalog import ToolCatalog
from taw_py.tools.mcp_tools import McpTools, load_mcp_tools
from taw_py.tools.memory_tools import register_memory_tools
from taw_py.tools.shell_tool import register_shell_tool
from taw_py.tools.skill_tools import register_skill_tools


def home_dir() -> Path:
    home = Path(os.environ.get("TAW_PY_HOME", Path.home() / ".taw-py"))
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home


def compaction_setting() -> CompactionSettings | None:
    """`TAW_CONTEXT_COMPACTION=off|eager`; anything else keeps the safety net (agent.md 5.1)."""
    mode = os.environ.get("TAW_CONTEXT_COMPACTION", "").strip().lower()
    return {"off": None, "eager": EAGER_COMPACTION}.get(mode, DEFAULT_COMPACTION)


def streaming_setting() -> bool:
    """`TAW_PY_STREAM=off` makes the conversation and the page wait for whole answers."""
    return os.environ.get("TAW_PY_STREAM", "").strip().lower() != "off"


def retrieval_setting(home: Path) -> Retrieval | None:
    """`TAW_RETRIEVAL=off|keyword`; by default local models are used when present (agent.md 5.2).

    Models are read from `TAW_MODELS_DIR` (default ~/.taw-py/models) and never downloaded here.
    """
    mode = os.environ.get("TAW_RETRIEVAL", "").strip().lower()
    if mode == "off":
        return None
    if mode == "keyword":
        return Retrieval(home / "index")
    models_dir = Path(os.environ.get("TAW_MODELS_DIR", MODELS_DIR))
    embedder, reranker, note = load_local_models(models_dir)
    if embedder is None or reranker is None:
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
        self.fabric.adopt(from_config(load_provider_config(), self.fabric.store))
        self.deps = replace(self.deps, model=self.fabric.adapter(self.fabric.default_model))

    def reload_mcp(self) -> None:
        """Reconnect MCP servers from the config file; their tools are replaced (agent.md 5.13)."""
        if self.mcp:
            self.deps.catalog.unregister(self.mcp.names)
            self.mcp.close()
            self._closers.remove(self.mcp.close)
        self.mcp = load_mcp_tools(self.deps.catalog, refuse=_refuse(self.enterprise))
        if self.mcp:
            self._closers.append(self.mcp.close)
        self.deps = replace(self.deps, extra_tools=self.mcp.names if self.mcp else ())

    def close(self) -> None:
        for close in reversed(self._closers):
            close()
        self._closers.clear()


def _catalog() -> tuple[ToolCatalog, Capabilities, Browser]:
    """The built-in tools; the shell and browser tools only where they can run (5.15, 5.16)."""
    catalog = ToolCatalog()
    register_builtin_tools(catalog)
    register_action_tools(catalog)
    register_memory_tools(catalog)
    register_skill_tools(catalog)
    sandbox = register_shell_tool(catalog, choose_sandbox(setting))
    browser = choose_browser(setting)
    register_browser_tool(catalog, browser)
    return catalog, sandbox, browser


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
    catalog, sandbox, browser = _catalog()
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
                   enterprise=enterprise)  # fmt: skip
    conversations = ConversationStore(home / "taw.sqlite")
    closers: list[Any] = [store.close, checkpoints.close, conversations.close, action_store.close,
                          memory_store.close, skill_store.close, observations.close,
                          browser_ledger.close]  # fmt: skip
    closers += [part.close for part in (retrieval, mcp) if part]
    runtime = Runtime(deps=deps, saver=SqliteSaver(checkpoints), conversations=conversations,
                   configured=model is None, actions=actions, memory=memory, fabric=fabric,
                   skills=skills, mcp=mcp, sandbox=sandbox, browser=browser,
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
