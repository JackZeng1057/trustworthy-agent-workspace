"""Where OpenAI-compatible providers differ in what they send back (design.md 9.57).

The wire format is shared; a few fields are not:
- cached input: OpenAI, Qwen and Kimi's guide nest it in `prompt_tokens_details`;
  DeepSeek has `prompt_cache_hit_tokens`; some Kimi examples put `cached_tokens` at the top;
- thinking: DeepSeek and Qwen send `reasoning_content`, Ollama and OpenRouter `reasoning`;
- tool calls: some models (Qwen, small local ones) write the call as JSON text instead of
  using `tool_calls`. Read as an answer, it would end the task on a line of JSON;
- the output limit: OpenAI's reasoning models refuse `max_tokens` (400) and take only
  `max_completion_tokens`, which every OpenAI chat model accepts (design.md 9.58);
- turning thinking on or off (`TAW_THINKING`), each maker in its own words (design.md 9.58):
  DeepSeek, 智谱 and Kimi `thinking.type`; 百炼 and 硅基流动 `enable_thinking`; OpenRouter
  `reasoning.enabled`. Elsewhere nothing is sent and the model's default stays.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any
from urllib.parse import urlsplit

from taw.domain.messages import ToolCall, Usage

REASONING = "reasoning_content"
# host fragment -> maker, for the request options that differ (first match wins)
_MAKERS = (
    ("deepseek.com", "deepseek"),
    ("dashscope", "dashscope"),
    ("moonshot", "moonshot"),
    ("bigmodel.cn", "zhipu"),
    ("z.ai", "zhipu"),
    ("siliconflow", "siliconflow"),
    ("openrouter.ai", "openrouter"),
    ("api.openai.com", "openai"),
)
REASONING_FIELDS = (REASONING, "reasoning")
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
_TAGGED = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)


def usage_of(usage: Any) -> Usage:
    """Token counts, with cached input read from whichever field the provider uses."""
    if usage is None:
        return Usage(source="estimate")
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", None)
    if cached is None:
        extra = getattr(usage, "model_extra", None) or {}
        cached = extra.get("prompt_cache_hit_tokens", extra.get("cached_tokens", 0))
    return Usage(
        input_tokens=int(usage.prompt_tokens or 0),
        cached_input_tokens=int(cached or 0),
        output_tokens=int(usage.completion_tokens or 0),
    )


def reasoning_of(delta: Any) -> tuple[str, str]:
    """(field, text) of a streamed piece of thinking; ("", "") when there is none."""
    for field in REASONING_FIELDS:
        text = getattr(delta, field, None)
        if isinstance(text, str) and text:
            return field, text
    return "", ""


def reasoning_block(field: str, text: str) -> tuple[dict[str, Any], ...]:
    """The thinking, kept to send back unchanged under the field it came in (design.md 9.40)."""
    return ({"type": REASONING, "text": text, "field": field or REASONING},) if text else ()


def calls_in_text(content: str, offered: set[str]) -> list[ToolCall]:
    """Tool calls a model wrote as text: the whole reply is the call(s), in plain JSON, a
    ```json fence or <tool_call> tags, each naming an offered tool. Anything else (a JSON
    answer the person asked for, a call to an unknown tool) stays the answer."""
    text = content.strip()
    if not text or not offered:
        return []
    tagged = _TAGGED.findall(text)
    if tagged and not _TAGGED.sub("", text).strip():
        pieces = tagged
    else:
        fenced = _FENCE.match(text)
        pieces = [fenced.group(1) if fenced else text]
    calls = [_one(piece, offered) for piece in pieces]
    return [call for call in calls if call] if all(calls) else []


def _one(piece: str, offered: set[str]) -> ToolCall | None:
    try:
        value = json.loads(piece)
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict) or value.get("name") not in offered:
        return None
    arguments = value.get("arguments", value.get("parameters", {}))
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return None
    if not isinstance(arguments, dict) or set(value) - {"name", "arguments", "parameters", "id"}:
        return None
    return {
        "id": f"call_text_{uuid.uuid4().hex[:16]}",
        "name": value["name"],
        "arguments": arguments,
    }


def maker_of(base_url: str) -> str:
    """Which maker an address belongs to ("" when unknown: a relay, a local runtime)."""
    host = (urlsplit(base_url).hostname or "").lower()
    return next((maker for part, maker in _MAKERS if part in host), "")


def output_limit_key(base_url: str) -> str:
    """The name of the output limit this maker takes."""
    return "max_completion_tokens" if maker_of(base_url) == "openai" else "max_tokens"


def thinking_options(base_url: str, thinking: str) -> dict[str, Any]:
    """`extra_body` fields that turn thinking on or off; {} for "" (the model's default) or a
    maker with no documented switch."""
    if thinking not in ("on", "off"):
        return {}
    on = thinking == "on"
    maker = maker_of(base_url)
    if maker in ("deepseek", "zhipu", "moonshot"):
        return {"thinking": {"type": "enabled" if on else "disabled"}}
    if maker in ("dashscope", "siliconflow"):
        return {"enable_thinking": on}
    if maker == "openrouter":
        return {"reasoning": {"enabled": on}}
    return {}
