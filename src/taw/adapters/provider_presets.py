"""Starting points for a new provider profile (agent.md 5.13): address and protocol filled in.

A preset only fills the form; the person adds the key and checks the model list.
Model names are given only where this project has used them; elsewhere they change
too often to guess, and the form asks for them. `kind` says where the data goes:
`official` is the model maker itself, `third_party` a service in between that sees
every request, `local` this computer.
"""

from __future__ import annotations

from typing import Any

PRESETS: tuple[dict[str, Any], ...] = (
    {"id": "deepseek", "label": "DeepSeek", "kind": "official", "protocol": "openai-compatible",
     "base_url": "https://api.deepseek.com/v1", "models": ["deepseek-chat", "deepseek-reasoner"],
     "key_page": "https://platform.deepseek.com/api_keys"},
    {"id": "anthropic", "label": "Anthropic Claude", "kind": "official",
     "protocol": "anthropic-native", "base_url": "https://api.anthropic.com",
     "models": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"],
     "key_page": "https://console.anthropic.com/settings/keys"},
    {"id": "openai", "label": "OpenAI", "kind": "official", "protocol": "openai-compatible",
     "base_url": "https://api.openai.com/v1", "models": [],
     "key_page": "https://platform.openai.com/api-keys"},
    {"id": "moonshot", "label": "月之暗面 Kimi", "kind": "official",
     "protocol": "openai-compatible", "base_url": "https://api.moonshot.cn/v1", "models": [],
     "key_page": "https://platform.moonshot.cn/console/api-keys"},
    {"id": "zhipu", "label": "智谱 GLM", "kind": "official", "protocol": "openai-compatible",
     "base_url": "https://open.bigmodel.cn/api/paas/v4", "models": [],
     "key_page": "https://open.bigmodel.cn/usercenter/apikeys"},
    {"id": "dashscope", "label": "阿里云百炼（通义）", "kind": "official",
     "protocol": "openai-compatible",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "models": [],
     "key_page": "https://bailian.console.aliyun.com/"},
    {"id": "siliconflow", "label": "硅基流动", "kind": "third_party",
     "protocol": "openai-compatible", "base_url": "https://api.siliconflow.cn/v1", "models": [],
     "key_page": "https://cloud.siliconflow.cn/account/ak"},
    {"id": "openrouter", "label": "OpenRouter", "kind": "third_party",
     "protocol": "openai-compatible", "base_url": "https://openrouter.ai/api/v1", "models": [],
     "key_page": "https://openrouter.ai/keys"},
    {"id": "ollama", "label": "Ollama（本机）", "kind": "local", "protocol": "ollama",
     "base_url": "", "models": [], "key_page": ""},
    {"id": "lmstudio", "label": "LM Studio（本机）", "kind": "local", "protocol": "lmstudio",
     "base_url": "", "models": [], "key_page": ""},
    {"id": "custom", "label": "自定义 / 中转站", "kind": "third_party",
     "protocol": "openai-compatible", "base_url": "", "models": [], "key_page": ""},
)  # fmt: skip
