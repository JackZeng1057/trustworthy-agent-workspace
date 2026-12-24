"""Tool Catalog: schema validation, size governance and spill to Artifact (design.md 4.4)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from taw.actions.service import ActionService
from taw.adapters.workspace import Workspace
from taw.domain.actions import Autonomy
from taw.domain.events import ArtifactStore
from taw.domain.messages import ToolSpec
from taw.domain.retrieval import Searcher
from taw.domain.tools import ToolFailure, ToolManifest, ToolResult
from taw.memory.service import MemoryService
from taw.skills.service import SkillService
from taw.tools.schema import compact_schema

PREVIEW_CHARS = 512


@dataclass(frozen=True)
class ToolContext:
    task_id: str
    artifacts: ArtifactStore
    workspace: Workspace | None = None
    searcher: Searcher | None = None
    # None: this task cannot propose file changes (design.md 5.6).
    actions: ActionService | None = None
    autonomy: Autonomy = "observe"
    # None: this task neither recalls nor proposes memory (design.md 5.7).
    memory: MemoryService | None = None
    scopes: tuple[str, ...] = ()
    # None: this task cannot propose skills (design.md 5.10).
    skills: SkillService | None = None
    check_lease: Callable[[], None] | None = None


@dataclass(frozen=True)
class RegisteredTool:
    manifest: ToolManifest
    input_model: type[BaseModel]
    handler: Callable[[Any, ToolContext], Any]
    # The JSON Schema to show the model when it is not the input model's (MCP tools).
    parameters: dict[str, Any] | None = None


def _problems(error: ValidationError) -> str:
    """Where and what, without repeating the input: that can be a whole file, sent twice."""
    found = error.errors(include_url=False, include_input=False, include_context=False)
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in found)


class ToolCatalog:
    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, tool: RegisteredTool) -> None:
        if tool.manifest.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.manifest.name}")
        self._tools[tool.manifest.name] = tool

    def unregister(self, names: tuple[str, ...]) -> None:
        """Drop tools (MCP servers reloaded); a running task calling one is told it is gone."""
        for name in names:
            self._tools.pop(name, None)

    def manifest(self, name: str) -> ToolManifest | None:
        tool = self._tools.get(name)
        return tool.manifest if tool else None

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self, names: list[str]) -> list[ToolSpec]:
        return [
            ToolSpec(
                name=name,
                description=self._tools[name].manifest.description,
                parameters=compact_schema(
                    self._tools[name].parameters
                    or self._tools[name].input_model.model_json_schema()
                ),
            )
            for name in sorted(set(names))
            if name in self._tools
        ]

    def validate(self, name: str, arguments: dict[str, Any]) -> BaseModel:
        """Parse model-supplied arguments; failures are for the model to fix."""
        tool = self._tools.get(name)
        if tool is None:
            raise ToolFailure(f"Tool not found: {name}")
        if "_unparsed" in arguments:  # set by the adapters; never a tool's own field
            raise ToolFailure(
                f"Invalid arguments for {name}: not valid JSON, so nothing ran. Send them again "
                "as one JSON object, with quotes and line breaks inside texts escaped"
            )
        try:
            return tool.input_model.model_validate(arguments)
        except ValidationError as error:
            raise ToolFailure(f"Invalid arguments for {name}: {_problems(error)}") from error

    def execute(self, name: str, parsed: BaseModel, context: ToolContext) -> ToolResult:
        tool = self._tools[name]
        if context.check_lease:
            context.check_lease()
        value = tool.handler(parsed, context)
        if context.check_lease:
            context.check_lease()
        serialized = json.dumps(value, ensure_ascii=False)
        size = len(serialized.encode())
        if size <= tool.manifest.max_result_bytes:
            return ToolResult(content=value, byte_size=size)
        artifact = context.artifacts.save_artifact(
            context.task_id, serialized, media_type="application/json", role="tool_result"
        )
        return ToolResult(
            content={
                "artifact_id": artifact.id,
                "preview": serialized[:PREVIEW_CHARS],
                "total_chars": len(serialized),
                "read_more": {"tool": "read_artifact", "arguments": {"artifact_id": artifact.id}},
                "note": "Result too large to inline; page through it with read_artifact.",
            },
            byte_size=size,
            truncated=True,
            artifact_id=artifact.id,
        )
