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
# What each finding means for the person, in the words the terminal shows.
SAY = {
    "thinking": "输出额度被思考用完，没给出答案",
    "no_usage": "服务商没返回 token 用量：统计和预算只能估算",
    "no_tools_listed": "已写在 TAW_MODELS_WITHOUT_TOOLS，按不支持处理",
    "no_call": "没有调用工具：读文件、搜索都做不了；写进 TAW_MODELS_WITHOUT_TOOLS 或换模型",
    "call_ok": "调用正确，参数完整",
    "result_ok": "能读懂工具结果并作答",
    "cache_unknown": "没有用量数据，无法判断缓存是否生效",
    "cache_miss": "相同开头连发三次都没命中：要么没有缓存，要么命中数用了别的字段名；"
    "这部分输入会全价计费",
    "context": "请按服务商文档写进 TAW_MODEL_CONTEXT_LIMIT_TOKENS",
    "claude": "Claude 走 OpenAI 兼容格式时用不上它的提示缓存；"
    "服务商支持的话设 TAW_MODEL_PROTOCOL=anthropic-native",
    "pdf": "经这个地址发给 DeepSeek 的 PDF 会内嵌发送，DeepSeek 会拒收；"
    "把它移出 TAW_MODELS_WITH_DOCUMENTS",
}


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
        report.add("工具调用", "skip", SAY["no_tools_listed"])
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
    took = f"{time.monotonic() - started:.1f} 秒"
    if isinstance(got, str):
        report.add("连通与回复", "fail", got)
        return False
    if got.finish_reason == "length" and not got.content.strip():
        report.add("连通与回复", "warn", f"{took}；{SAY['thinking']}")
    elif "TAW-OK" in got.content:
        report.add("连通与回复", "ok", took)
    else:
        report.add("连通与回复", "warn", f"{took}；没按要求回复：{got.content[:60]!r}")
    if got.usage.source == "provider" and got.usage.input_tokens > 0:
        used = f"输入 {got.usage.input_tokens} · 输出 {got.usage.output_tokens} token"
        report.add("用量返回", "ok", used)
    else:
        report.add("用量返回", "warn", SAY["no_usage"])
    return True


def _tools(call: _Caller, report: ModelReport) -> None:
    """A tool call with the right arguments, then its result sent back and used."""
    asked = [user("Use the lookup_order tool to find order O0123, then tell me its amount.")]
    got = call(asked, (LOOKUP,))
    if isinstance(got, str):
        report.add("工具调用", "fail", got)
        return
    calls = [c for c in got.tool_calls if c["name"] == LOOKUP.name]
    if not calls:
        report.add("工具调用", "fail", SAY["no_call"])
        return
    if calls[0]["arguments"].get("order_id") != ORDER["order_id"]:
        report.add("工具调用", "fail", f"参数不对：{calls[0]['arguments']}")
        return
    report.add("工具调用", "ok", SAY["call_ok"])
    sent = assistant(got.content, list(got.tool_calls), got.provider_blocks)
    results = [tool(c["id"], _result(c["name"])) for c in got.tool_calls]
    answer = call([*asked, sent, *results], (LOOKUP,))
    if isinstance(answer, str):
        report.add("工具结果回传", "fail", answer)
    elif str(ORDER["amount"]) in answer.content.replace(",", ""):
        report.add("工具结果回传", "ok", SAY["result_ok"])
    else:
        report.add("工具结果回传", "warn", f"没用上工具结果：{answer.content[:60]!r}")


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
            return Check("提示缓存", "fail", last)
        sleep(wait)
        last = call(messages)
        if isinstance(last, ModelResponse) and last.usage.cached_input_tokens > 0:
            share = last.usage.cached_input_tokens / max(last.usage.input_tokens, 1)
            return Check("提示缓存", "ok", f"重复请求 {share:.0%} 的输入命中缓存")
    if isinstance(last, str):
        return Check("提示缓存", "fail", last)
    if last.usage.source != "provider":
        return Check("提示缓存", "warn", SAY["cache_unknown"])
    return Check("提示缓存", "warn", SAY["cache_miss"])


def config_notes(config: ProviderConfig, model: str) -> list[Check]:
    """What the settings say about this model, without a call."""
    notes: list[Check] = []
    name = model.lower()
    if model not in config.context_limits and not setting("TAW_MODEL_CONTEXT_LIMIT_TOKENS"):
        default = f"按默认 {config.limit_for(model):,} token 计算；{SAY['context']}"
        notes.append(Check("上下文上限", "note", default))
    if "claude" in name and config.protocol != "anthropic-native":
        notes.append(Check("协议", "warn", SAY["claude"]))
    inline_pdf = config.protocol == "openai-compatible" and not uploads_documents(config.base_url)
    if model in config.with_documents and "deepseek" in name and inline_pdf:
        notes.append(Check("PDF", "warn", SAY["pdf"]))
    return notes
