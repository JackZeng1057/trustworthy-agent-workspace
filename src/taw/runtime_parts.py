"""The parts of a runtime besides its stores: the run's dependencies, the enterprise gate
and multi-agent workers (design.md 8.1, 5.22). Split from `runtime.py` to keep each short."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from taw.actions.service import ActionService
from taw.adapters.attachment_store import AttachmentStore
from taw.adapters.config import load_provider_config, setting
from taw.adapters.delta_hub import DeltaHub
from taw.adapters.enterprise_file import load_enterprise
from taw.adapters.enterprise_store import SqliteDecisionStore
from taw.adapters.industry_store import IndustryStore
from taw.adapters.observation_store import SqliteObservationStore
from taw.adapters.orchestration_store import SqliteOrchestrationStore
from taw.adapters.provider_profiles import active
from taw.adapters.sqlite_store import SqliteStore
from taw.adapters.task_leases import TaskLeases
from taw.domain.events import ModelAdapter
from taw.domain.orchestration import Coordinator
from taw.enterprise.packs import IndustryPacks
from taw.enterprise.service import Enterprise
from taw.enterprise.teams import EnterpriseTeams
from taw.harness.state import RunDeps
from taw.memory.service import MemoryService
from taw.models.fabric import ModelFabric
from taw.models.setup import from_adapters, from_config, route_location
from taw.orchestration.service import OrchestrationService
from taw.runtime_settings import compaction_setting, retrieval_setting, streaming_setting
from taw.skills.service import SkillService
from taw.tools.catalog import ToolCatalog
from taw.tools.mcp_tools import McpTools

if TYPE_CHECKING:
    from taw.runtime import Runtime


def track(closers: list[Any], resource: Any) -> Any:
    if resource is not None:
        closers.append(resource.close)
    return resource


def models_for(
    observations: SqliteObservationStore,
    model: ModelAdapter | None,
    more_models: tuple[ModelAdapter, ...],
) -> ModelFabric:
    """The given models (tests, demos), else those of the provider settings in force."""
    if model:
        return from_adapters((model, *more_models), observations)
    return from_config(load_provider_config(), observations)


def run_deps(  # noqa: PLR0913  (the parts a run needs, by name)
    home: Path,
    closers: list[Any],
    *,
    fabric: ModelFabric,
    catalog: ToolCatalog,
    mcp: McpTools | None,
    actions: ActionService,
    memory: MemoryService,
    skills: SkillService,
    enterprise: Enterprise | None,
    configured: bool,
    stream: bool,
) -> RunDeps:
    db = home / "taw.sqlite"
    return RunDeps(
        model=fabric.adapter(fabric.default_model),
        catalog=catalog,
        store=track(closers, SqliteStore(db)),
        compaction=compaction_setting(),
        retrieval=track(closers, retrieval_setting(home)),
        extra_tools=mcp.names if mcp else (),
        extra_groups=mcp.groups if mcp else {},
        actions=actions,
        memory=memory,
        fabric=fabric,
        route_location=route_location(),
        deltas=DeltaHub() if stream and streaming_setting() else None,
        leases=track(closers, TaskLeases(db)),
        skills=skills,
        attachments=AttachmentStore(home / "attachments"),
        enterprise=enterprise,
        provider=active() if configured else "",
    )


def enterprise_gate(home: Path) -> Enterprise | None:
    """The enterprise gate when `enterprise.json` exists; a bad file stops here (5.22.1)."""
    file = load_enterprise(home)
    return Enterprise(file, SqliteDecisionStore(home / "taw.sqlite")) if file else None


def mcp_refusal(enterprise: Enterprise | None) -> Callable[[str, dict[str, Any]], str] | None:
    return enterprise.mcp_problem if enterprise else None


def govern(runtime: Runtime, enterprise: Enterprise, home: Path) -> None:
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


def add_orchestration(runtime: Runtime, home: Path) -> None:
    """Workers run on whatever `runtime.deps` is when they start (models may be reloaded)."""
    ledger = SqliteOrchestrationStore(home / "taw.sqlite")
    runtime._closers.append(ledger.close)
    # On unless switched off (design.md 5.27); each question still says whether it wants them.
    enabled = setting("TAW_MULTI_AGENT_ENABLED").strip().lower() not in {"false", "off", "0", "no"}
    runtime.orchestration = OrchestrationService(
        Coordinator(enabled), ledger, lambda: runtime.deps, runtime.saver
    )
    runtime._closers.append(runtime.orchestration.close)
    if enabled:
        runtime.deps = replace(runtime.deps, helpers=runtime.orchestration)
