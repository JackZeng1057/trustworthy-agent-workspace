"""Tool manifests and results (design.md 4.4)."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SideEffect = Literal["none", "local_read", "network_read", "local_write"]
REREADABLE: frozenset[str] = frozenset({"none", "local_read", "network_read"})


class ToolManifest(BaseModel):
    """Everything the runtime needs to govern a tool before running it."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    description: str = Field(min_length=1, max_length=2_000)
    side_effect: SideEffect = "local_read"
    idempotent: bool = True
    # Each call waits for a person's approval before it runs (design.md 5.3): an external write.
    requires_approval: bool = False
    max_result_bytes: int = Field(default=32_768, ge=256, le=1_048_576)

    @property
    def rereadable(self) -> bool:
        """Safe to drop from context and run again (design.md 2: context safety net)."""
        return self.idempotent and self.side_effect in REREADABLE


class ToolResult(BaseModel):
    """What a tool call produced, after size governance."""

    model_config = ConfigDict(frozen=True)

    content: Any
    byte_size: int
    truncated: bool = False
    artifact_id: str | None = None


class ToolFailure(Exception):
    """A failure the model can recover from: it is told and may choose again."""


def call_fingerprint(name: str, arguments: dict[str, Any]) -> str:
    """Identity of a call by what it ran with, for duplicate blocking and release."""
    canonical = json.dumps(arguments, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{name}:{canonical}".encode()).hexdigest()
