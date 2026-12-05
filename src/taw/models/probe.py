"""Real calls that show whether a provider works with TAW (`taw probe`, design.md 5.8).

`taw doctor` reads local settings only. A relay or another non-official endpoint can
take the key and still break what TAW relies on: a reply at all, token usage in the
stream (budgets and statistics), tool calls, tool results sent back, the prompt cache.
Each model gets about six small calls, some 10k input tokens in all (mostly the cache
check), and one verdict per check. Settings that look wrong for the model are noted
without any call.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from taw.adapters.config import ProviderConfig, setting
from taw.adapters.provider_files import uploads_documents
from taw.domain.events import ModelAdapter
from taw.domain.messages import (
    Message,
    ModelRequest,
    ModelResponse,
    ToolSpec,
    Usage,
    assistant,
    system,
    tool,
    user,
)
from taw.i18n import t
from taw.models.probe_text import check_name, say

Verdict = Literal["ok", "warn", "fail", "skip", "note"]
Sleep = Callable[[float], None]
REPLY_TOKENS = 1_024  # room for a thinking model to think before a short answer
CACHE_LINES = 220  # about 3k tokens: above every provider's minimum cacheable prefix
CACHE_WAITS_S = (2.0, 6.0)  # DeepSeek builds its cache within seconds, not at once
ORDER = {"order_id": "O0123", "amount": 4765, "status": "paid"}
LOOKUP = ToolSpec(
    name="lookup_order",
    description="Look up one order by its id; returns its amount and status.",
    parameters={
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    },
)
_KEYLIKE = re.compile(r"\b(sk|key|token)[-_][A-Za-z0-9_-]{8,}", re.IGNORECASE)


@dataclass(frozen=True)
class Check:
    name: str
    verdict: Verdict
    detail: str


@dataclass
class ModelReport:
    model: str
    checks: list[Check] = field(default_factory=list)
    usage: list[Usage] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(check.verdict == "fail" for check in self.checks)

    @property
    def input_tokens(self) -> int:
        return sum(u.input_tokens for u in self.usage)

    def add(self, name: str, verdict: Verdict, detail: str) -> None:
        self.checks.append(Check(name, verdict, detail))


def probe_model(
    adapter: ModelAdapter, config: ProviderConfig, sleep: Sleep = time.sleep
) -> ModelReport:
    """Every check for one model; a model that cannot answer at all gets no further calls."""
    report = ModelReport(adapter.model_id)
    report.checks += config_notes(config, adapter.model_id)
    call = _Caller(adapter, config.api_key, report)
    if not _reply(call, report):
        return report
    if adapter.model_id in config.without_tools:
        report.add(check_name("tools"), "skip", say("no_tools_listed"))
    else:
        _tools(call, report)
    report.checks.append(_cache(call, sleep))
    return report


class _Caller:
    """One real call; an error becomes text with anything key-like taken out."""

    def __init__(self, adapter: ModelAdapter, key: str, report: ModelReport) -> None:
        self.adapter, self._key, self._report = adapter, key, report

    def __call__(
        self, messages: list[Message], tools: tuple[ToolSpec, ...] = ()
    ) -> ModelResponse | str:
        request = ModelRequest(
            messages=tuple(messages), tools=tools, max_output_tokens=REPLY_TOKENS
        )
        try:
            response = self.adapter.generate(request)
        except Exception as error:  # any provider failure is a finding, not a crash
            return self.redact(f"{type(error).__name__}: {error}")[:300]
        self._report.usage.append(response.usage)
        return response

    def redact(self, text: str) -> str:
        if self._key and len(self._key) >= 8:
            text = text.replace(self._key, "***")
        return _KEYLIKE.sub(lambda m: f"{m.group(1)}-***", text)


def _reply(call: _Caller, report: ModelReport) -> bool:
    started = time.monotonic()
    got = call([user("Reply with exactly this text and nothing else: TAW-OK")])
    took = t("{:.1f} s", "{:.1f} 秒").format(time.monotonic() - started)
    if isinstance(got, str):
        report.add(check_name("reply"), "fail", got)
        return False
    if got.finish_reason == "length" and not got.content.strip():
        report.add(check_name("reply"), "warn", took + t("; ", "；") + say("thinking"))
    elif "TAW-OK" in got.content:
        report.add(check_name("reply"), "ok", took)
    else:
        report.add(
            check_name("reply"),
            "warn",
            took
            + t(
                f"; did not reply as asked: {got.content[:60]!r}",
                f"；没按要求回复：{got.content[:60]!r}",
            ),
        )
    if got.usage.source == "provider" and got.usage.input_tokens > 0:
        got_in, got_out = got.usage.input_tokens, got.usage.output_tokens
        used = t(
            f"input {got_in} · output {got_out} tokens", f"输入 {got_in} · 输出 {got_out} token"
        )
        report.add(check_name("usage"), "ok", used)
    else:
        report.add(check_name("usage"), "warn", say("no_usage"))
    return True


def _tools(call: _Caller, report: ModelReport) -> None:
    """A tool call with the right arguments, then its result sent back and used."""
    asked = [user("Use the lookup_order tool to find order O0123, then tell me its amount.")]
    got = call(asked, (LOOKUP,))
    if isinstance(got, str):
        report.add(check_name("tools"), "fail", got)
        return
    calls = [c for c in got.tool_calls if c["name"] == LOOKUP.name]
    if not calls:
        report.add(check_name("tools"), "fail", say("no_call"))
        return
    if calls[0]["arguments"].get("order_id") != ORDER["order_id"]:
        report.add(
            check_name("tools"),
            "fail",
            t("wrong arguments: ", "参数不对：") + str(calls[0]["arguments"]),
        )
        return
    report.add(check_name("tools"), "ok", say("call_ok"))
    sent = assistant(got.content, list(got.tool_calls), got.provider_blocks)
    results = [tool(c["id"], _result(c["name"])) for c in got.tool_calls]
    answer = call([*asked, sent, *results], (LOOKUP,))
    if isinstance(answer, str):
        report.add(check_name("result"), "fail", answer)
    elif str(ORDER["amount"]) in answer.content.replace(",", ""):
        report.add(check_name("result"), "ok", say("result_ok"))
    else:
        report.add(
            check_name("result"),
            "warn",
            t("did not use the tool result: ", "没用上工具结果：") + repr(answer.content[:60]),
        )


def _result(name: str) -> str:
    return json.dumps(ORDER) if name == LOOKUP.name else '{"error": "unknown tool"}'


def _cache(call: _Caller, sleep: Sleep) -> Check:
    """The same long prefix up to three times; a fresh nonce keeps earlier runs out."""
    nonce = secrets.token_hex(6)
    rules = "\n".join(
        f"Rule {n}: record {n} of batch {nonce} is kept for {n * 7 % 97 + 3} days."
        for n in range(1, CACHE_LINES + 1)
    )
    messages = [system(f"Reference rules:\n{rules}"), user("Reply with OK.")]
    last = call(messages)
    for wait in CACHE_WAITS_S:
        if isinstance(last, str):
            return Check(check_name("cache"), "fail", last)
        sleep(wait)
        last = call(messages)
        if isinstance(last, ModelResponse) and last.usage.cached_input_tokens > 0:
            share = last.usage.cached_input_tokens / max(last.usage.input_tokens, 1)
            return Check(
                check_name("cache"),
                "ok",
                t(
                    f"{share:.0%} of a repeated request's input hit the cache",
                    f"重复请求 {share:.0%} 的输入命中缓存",
                ),
            )
    if isinstance(last, str):
        return Check(check_name("cache"), "fail", last)
    if last.usage.source != "provider":
        return Check(check_name("cache"), "warn", say("cache_unknown"))
    return Check(check_name("cache"), "warn", say("cache_miss"))


def config_notes(config: ProviderConfig, model: str) -> list[Check]:
    """What the settings say about this model, without a call."""
    notes: list[Check] = []
    name = model.lower()
    if model not in config.context_limits and not setting("TAW_MODEL_CONTEXT_LIMIT_TOKENS"):
        limit = config.limit_for(model)
        default = t(
            f"counted as the default {limit:,} tokens; ", f"按默认 {limit:,} token 计算；"
        ) + say("context")
        notes.append(Check(check_name("context"), "note", default))
    if "claude" in name and config.protocol != "anthropic-native":
        notes.append(Check(check_name("protocol"), "warn", say("claude")))
    inline_pdf = config.protocol == "openai-compatible" and not uploads_documents(config.base_url)
    if model in config.with_documents and "deepseek" in name and inline_pdf:
        notes.append(Check(check_name("pdf"), "warn", say("pdf")))
    return notes
