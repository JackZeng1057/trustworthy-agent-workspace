"""Provider-neutral conversation messages, model requests and usage (design.md 4.3).

Messages are plain JSON-compatible dicts so they survive LangGraph checkpoints
unchanged; the helpers here are the only place their shape is spelled out.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict


class ToolCall(TypedDict):
    id: str
    name: str
    arguments: dict[str, Any]


class Message(TypedDict, total=False):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall]
    tool_call_id: str
    # Attached images (design.md 5.12): SHA-256 references in state, data URLs when sent.
    images: list[str]
    image_urls: list[str]
    # Attached PDFs (design.md 5.20): references in state, (file name, data URL) when sent,
    # and their estimated tokens for context accounting.
    documents: list[str]
    document_files: list[tuple[str, str]]
    document_tokens: int
    # The provider's raw assistant content (Anthropic: thinking with its signature, text,
    # tool calls), sent back unchanged within a task (design.md 5.21).
    provider_blocks: list[dict[str, Any]]


class Usage(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    source: Literal["provider", "estimate"] = "provider"

    @property
    def uncached_input_tokens(self) -> int:
        return max(0, self.input_tokens - self.cached_input_tokens)


class ToolSpec(BaseModel):
    """What the model sees of a tool: name, description, JSON Schema."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    parameters: dict[str, Any]


class ModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...] = ()
    max_output_tokens: int = 4_000


class ModelResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage = Usage()
    finish_reason: str = "stop"
    provider_blocks: tuple[dict[str, Any], ...] = ()


def system(content: str) -> Message:
    return {"role": "system", "content": content}


def user(content: str) -> Message:
    return {"role": "user", "content": content}


def assistant(
    content: str,
    tool_calls: list[ToolCall] | None = None,
    provider_blocks: tuple[dict[str, Any], ...] = (),
) -> Message:
    message: Message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    if provider_blocks:
        message["provider_blocks"] = list(provider_blocks)
    return message


def without_provider_blocks(messages: list[Message]) -> list[Message]:
    """The history with every kept provider block dropped (after it was edited, 5.21)."""
    return [{k: v for k, v in m.items() if k != "provider_blocks"} for m in messages]  # type: ignore[misc]


def tool(tool_call_id: str, content: str) -> Message:
    return {"role": "tool", "tool_call_id": tool_call_id, "content": content}
