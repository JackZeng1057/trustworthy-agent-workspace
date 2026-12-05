"""What `taw probe` says about each check, in English and Chinese (design.md 9.74)."""

from __future__ import annotations

from taw.i18n import t

# What each finding means for the person, in the words the terminal shows (en, zh).
SAY = {
    "thinking": (
        "the output allowance went on thinking; no answer came",
        "输出额度被思考用完，没给出答案",
    ),
    "no_usage": (
        "the provider returned no token usage: counts and budgets can only be estimated",
        "服务商没返回 token 用量：统计和预算只能估算",
    ),
    "no_tools_listed": (
        "listed in TAW_MODELS_WITHOUT_TOOLS, treated as not supported",
        "已写在 TAW_MODELS_WITHOUT_TOOLS，按不支持处理",
    ),
    "no_call": (
        "no tool was called: it cannot read files or search; list it in"
        " TAW_MODELS_WITHOUT_TOOLS or use another model",
        "没有调用工具：读文件、搜索都做不了；写进 TAW_MODELS_WITHOUT_TOOLS 或换模型",
    ),
    "call_ok": ("called correctly, with every argument", "调用正确，参数完整"),
    "result_ok": ("read the tool result and answered with it", "能读懂工具结果并作答"),
    "cache_unknown": (
        "no usage data, so whether the cache works cannot be told",
        "没有用量数据，无法判断缓存是否生效",
    ),
    "cache_miss": (
        "the same opening sent three times never hit: either there is no cache or the hits"
        " are reported under another field name; that input is billed at full price",
        "相同开头连发三次都没命中：要么没有缓存，要么命中数用了别的字段名；这部分输入会全价计费",
    ),
    "context": (
        "set TAW_MODEL_CONTEXT_LIMIT_TOKENS from the provider's docs",
        "请按服务商文档写进 TAW_MODEL_CONTEXT_LIMIT_TOKENS",
    ),
    "claude": (
        "Claude through the OpenAI-compatible format cannot use its prompt cache;"
        " if the provider supports it, set TAW_MODEL_PROTOCOL=anthropic-native",
        "Claude 走 OpenAI 兼容格式时用不上它的提示缓存；"
        "服务商支持的话设 TAW_MODEL_PROTOCOL=anthropic-native",
    ),
    "pdf": (
        "PDFs sent to DeepSeek through this address go inline, and DeepSeek refuses them;"
        " take it out of TAW_MODELS_WITH_DOCUMENTS",
        "经这个地址发给 DeepSeek 的 PDF 会内嵌发送，DeepSeek 会拒收；"
        "把它移出 TAW_MODELS_WITH_DOCUMENTS",
    ),
}
# The name of each check (en, zh).
NAMES = {
    "reply": ("Reply", "连通与回复"),
    "usage": ("Usage report", "用量返回"),
    "tools": ("Tool call", "工具调用"),
    "result": ("Tool result", "工具结果回传"),
    "cache": ("Prompt cache", "提示缓存"),
    "context": ("Context limit", "上下文上限"),
    "protocol": ("Protocol", "协议"),
    "pdf": ("PDF", "PDF"),
}


def say(key: str) -> str:
    return t(*SAY[key])


def check_name(key: str) -> str:
    return t(*NAMES[key])
