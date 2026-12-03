"""What OpenAI-compatible providers send back differently (design.md 9.57)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from taw.adapters.openai_compatible import _with_text_calls, to_wire
from taw.adapters.provider_quirks import calls_in_text, reasoning_block, reasoning_of, usage_of
from taw.domain.messages import ModelRequest, ModelResponse, ToolSpec, assistant

OFFERED = {"read_workspace_file", "search_workspace"}


def _usage(details: Any = None, **extra: int) -> SimpleNamespace:
    return SimpleNamespace(
        prompt_tokens=100, completion_tokens=5, prompt_tokens_details=details, model_extra=extra
    )


@pytest.mark.parametrize(
    ("usage", "cached"),
    [
        (_usage(SimpleNamespace(cached_tokens=64)), 64),  # OpenAI, Qwen, Kimi's guide
        (_usage(prompt_cache_hit_tokens=80), 80),  # DeepSeek
        (_usage(cached_tokens=30), 30),  # Kimi's top-level example
        (_usage(), 0),
    ],
)
def test_cached_input_is_read_from_each_providers_field(usage: Any, cached: int) -> None:
    read = usage_of(usage)
    assert (read.input_tokens, read.cached_input_tokens, read.output_tokens) == (100, cached, 5)


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_thinking_goes_back_under_the_field_it_came_in(field: str) -> None:
    named, text = reasoning_of(SimpleNamespace(**{field: "step one"}))
    assert (named, text) == (field, "step one")
    blocks = reasoning_block(named, text)
    wire = to_wire(assistant("answer", [], blocks))
    assert wire[field] == "step one"
    assert reasoning_of(SimpleNamespace(content="x")) == ("", "")


@pytest.mark.parametrize(
    "text",
    [
        '{"name": "read_workspace_file", "arguments": {"path": "a.py"}}',
        '```json\n{"name": "read_workspace_file", "arguments": {"path": "a.py"}}\n```',
        '<tool_call>\n{"name": "read_workspace_file",'
        ' "arguments": "{\\"path\\": \\"a.py\\"}"}\n</tool_call>',
        '{"name": "read_workspace_file", "parameters": {"path": "a.py"}}',
    ],
)
def test_a_call_written_as_text_is_read_as_the_call(text: str) -> None:
    (call,) = calls_in_text(text, OFFERED)
    assert call["name"] == "read_workspace_file" and call["arguments"] == {"path": "a.py"}


def test_several_tagged_calls_become_several_calls() -> None:
    text = (
        '<tool_call>{"name": "search_workspace", "arguments": {"query": "tax"}}</tool_call>\n'
        '<tool_call>{"name": "read_workspace_file", "arguments": {"path": "a.py"}}'
        "</tool_call>"
    )
    calls = calls_in_text(text, OFFERED)
    assert [c["name"] for c in calls] == ["search_workspace", "read_workspace_file"]
    assert calls[0]["id"] != calls[1]["id"]


@pytest.mark.parametrize(
    "text",
    [
        '{"name": "read_file", "arguments": {"path": "a.py"}}',  # not an offered tool
        'I will read it: {"name": "read_workspace_file", "arguments": {"path": "a.py"}}',  # prose
        '{"name": "read_workspace_file", "arguments": {}, "total": 3}',  # shaped like data
        '{"name": "Alice", "age": 3}',
        "TAX_RATE is 0.08",
        "",
        '<tool_call>{"name": "read_workspace_file"}</tool_call> and some words',
    ],
)
def test_anything_else_stays_the_answer(text: str) -> None:
    assert calls_in_text(text, OFFERED) == []


def test_the_adapter_turns_a_text_call_into_a_real_one_only_when_tools_are_offered() -> None:
    spec = ToolSpec(name="read_workspace_file", description="d", parameters={"type": "object"})
    said = ModelResponse(content='{"name": "read_workspace_file", "arguments": {"path": "a.py"}}')
    with_tools = _with_text_calls(said, ModelRequest(messages=(), tools=(spec,)))
    assert with_tools.content == "" and with_tools.finish_reason == "tool_calls"
    assert with_tools.tool_calls[0]["arguments"] == {"path": "a.py"}
    assert _with_text_calls(said, ModelRequest(messages=())) == said  # no tools: it is the answer
