"""A scripted stand-in model and helpers for the public offline checks (see conftest.py).

Kept apart from conftest.py so the private suite's own `conftest` never shadows it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from taw.domain.messages import ModelRequest, ModelResponse, ToolCall, Usage

Step = Callable[[ModelRequest], ModelResponse]


class ScriptedModel:
    """Answers call N with step N and keeps every request the harness sent."""

    model_id = "scripted"
    context_limit_tokens = 128_000
    images = documents = "unsupported"

    def __init__(self, steps: list[Step]) -> None:
        self.steps = steps
        self.requests: list[ModelRequest] = []

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if len(self.requests) > len(self.steps):
            raise AssertionError(f"unexpected model call #{len(self.requests)}")
        return self.steps[len(self.requests) - 1](request)

    def offered(self, call: int = 0) -> set[str]:
        return {spec.name for spec in self.requests[call].tools}


def call(name: str, call_id: str = "c1", **arguments: Any) -> Step:
    tool_call: ToolCall = {"id": call_id, "name": name, "arguments": arguments}
    usage = Usage(input_tokens=100, output_tokens=5)
    return lambda _request: ModelResponse(tool_calls=(tool_call,), usage=usage)


def answer(text: str) -> Step:
    usage = Usage(input_tokens=100, output_tokens=5)
    return lambda _request: ModelResponse(content=text, usage=usage)


def last_tool_result(request: ModelRequest) -> Any:
    """The newest tool message as data (undoes `taw.domain.rendering.tool_text`)."""
    text = [m for m in request.messages if m["role"] == "tool"][-1]["content"]
    head, *rest = re.split(r"\n--- ([\w.]+) ---\n", text)
    value = json.loads(head)
    for name, block in zip(rest[::2], rest[1::2], strict=True):
        target = value
        *parents, key = name.split(".")
        for parent in parents:
            target = target[parent]
        target[key] = block
    return value
