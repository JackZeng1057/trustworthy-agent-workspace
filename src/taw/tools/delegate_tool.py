"""`delegate`: the model hands parts of its task to read-only helpers (design.md 5.27).

One task is a sub-agent call, two or three run side by side. The run itself carries it out
(harness/delegate_step.py), because it needs the task's budget, events and stop signal; the
catalog only holds the definition and checks the arguments.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.orchestration import MAX_WORKERS
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

DELEGATE = "delegate"
# Three reports of up to 6,000 characters, three bytes each in Chinese, plus the head.
RESULT_BYTES = 65_536
_DESCRIPTION = (
    "Send 1-3 helper agents to work at the same time on separate parts of the request; returns "
    "their reports. When the request covers two or more areas, modules or questions that would "
    "each take several reads, call this first, one task per part, before reading them yourself: "
    "each part gets a closer reading and your context stays small. A question one or two "
    "lookups can settle: do it yourself. Helpers can only read and see none of this "
    "conversation, so each task must stand on its own: what to find out, where to look, what to "
    "report with file:line."
)


class HelperTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        min_length=1, max_length=60, description="A few words, in the user's language"
    )
    task: str = Field(
        min_length=1, max_length=4_000, description="What to find out, where, what to report"
    )


class DelegateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tasks: list[HelperTask] = Field(min_length=1, max_length=MAX_WORKERS)


def _handled_by_the_tools_node(_args: BaseModel, _context: ToolContext) -> Any:
    raise ToolFailure("delegate is handled by the run itself")


def register_delegate_tool(catalog: ToolCatalog) -> None:
    """Not idempotent: a second run costs tokens again, so its result is never folded away."""
    manifest = ToolManifest(
        name=DELEGATE,
        description=_DESCRIPTION,
        side_effect="none",
        idempotent=False,
        max_result_bytes=RESULT_BYTES,
    )
    catalog.register(RegisteredTool(manifest, DelegateInput, _handled_by_the_tools_node))
