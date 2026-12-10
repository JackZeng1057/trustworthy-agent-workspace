"""Explicit cache marks on 百炼 (cache_marks.py): where they go, and where they never go."""

from __future__ import annotations

from typing import Any

import pytest

from taw.adapters.cache_marks import MARK, mark_cache, marks_cache
from taw.adapters.openai_compatible import OpenAICompatibleModel
from taw.domain.messages import Message

BAILIAN = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def _marked_at(wired: list[dict[str, Any]]) -> list[int]:
    return [
        i
        for i, wire in enumerate(wired)
        if isinstance(wire["content"], list)
        and any(part.get("cache_control") == MARK for part in wire["content"])
    ]


@pytest.mark.parametrize(
    ("base_url", "model", "marks"),
    [
        (BAILIAN, "qwen-plus", True),
        (BAILIAN, "Qwen3.7-Plus", True),
        (BAILIAN, "qwen-max", False),  # only the automatic cache there
        ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen-plus", False),
        ("https://api.deepseek.com", "deepseek-flash", False),
    ],
)
def test_only_listed_bailian_models_are_marked(base_url: str, model: str, marks: bool) -> None:
    assert marks_cache(base_url, model) is marks


def test_marks_go_on_the_start_and_the_ends_of_the_last_two_requests() -> None:
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    wired: list[dict[str, Any]] = [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "fix the bug"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c1", "content": "file text"},
    ]
    marked = mark_cache(wired)
    assert _marked_at(marked) == [0, 1, 3]
    assert marked[2] == wired[2]  # a reply is never marked
    assert marked[1]["content"] == [{"type": "text", "text": "fix the bug", "cache_control": MARK}]
    assert wired[1]["content"] == "fix the bug"  # the input is left as it was


def test_a_message_with_an_image_marks_its_text_part() -> None:
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}
    wired = [{"role": "user", "content": [{"type": "text", "text": "what is this"}, image]}]
    assert mark_cache(wired)[0]["content"] == [
        {"type": "text", "text": "what is this", "cache_control": MARK},
        image,
    ]


def test_empty_messages_stay_unmarked() -> None:
    assert mark_cache([{"role": "user", "content": ""}]) == [{"role": "user", "content": ""}]
    assert mark_cache([]) == []


def test_the_adapter_marks_bailian_requests_only() -> None:
    messages: list[Message] = [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "hello"},
    ]
    qwen = OpenAICompatibleModel(base_url=BAILIAN, api_key="test", model="qwen-plus")
    deepseek = OpenAICompatibleModel(
        base_url="https://api.deepseek.com", api_key="test", model="deepseek-flash"
    )
    assert _marked_at(qwen.wire_messages(messages)) == [0, 1]
    assert [wire["content"] for wire in deepseek.wire_messages(messages)] == ["rules", "hello"]
