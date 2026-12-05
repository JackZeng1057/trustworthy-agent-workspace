"""Starting points for a new provider profile (design.md 5.13, 9.58): address and protocol set.

A preset only fills the form; the person adds the key and checks the model list.
Model names are given only where this project has used them or the maker's docs name
them as current; elsewhere they change too often to guess, and the model list the key
can see (`GET /models`, design.md 9.58) fills them in. `kind` says where the data goes:
`official` is the model maker itself, `third_party` a service in between that sees
every request, `local` this computer.

Each maker's docs, read 2026-11-30:
- DeepSeek: https://api-docs.deepseek.com/ (deepseek-chat and deepseek-reasoner retired
  2026-07-24, thinking on by default); the model list a real key saw on 2026-11-30 was
  deepseek-flash and deepseek-v4-pro, so those are given;
- 阿里云百炼: https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope
  (Beijing and Singapore keys differ; each works only on its own region's address);
- Kimi: https://platform.kimi.ai/docs/api/overview (api.moonshot.cn in China, api.moonshot.ai
  elsewhere);
- 智谱: https://docs.bigmodel.cn/cn/guide/develop/openai/introduction, and Z.ai
  https://docs.z.ai/api-reference/introduction for the international platform;
- 硅基流动: https://docs.siliconflow.cn/cn/api-reference/chat-completions/chat-completions
  (api.siliconflow.cn for Chinese accounts, api.siliconflow.com for global ones).
"""

from __future__ import annotations

from typing import Any

from taw.i18n import t

PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://api.deepseek.com",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "key_page": "https://platform.deepseek.com/api_keys",
    },
    {
        "id": "anthropic",
        "label": "Anthropic Claude",
        "kind": "official",
        "protocol": "anthropic-native",
        "base_url": "https://api.anthropic.com",
        "models": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"],
        "key_page": "https://console.anthropic.com/settings/keys",
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://api.openai.com/v1",
        "models": [],
        "key_page": "https://platform.openai.com/api-keys",
    },
    {
        "id": "moonshot",
        "label": "月之暗面 Kimi",
        "label_en": "Moonshot Kimi",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://api.moonshot.cn/v1",
        "models": [],
        "key_page": "https://platform.moonshot.cn/console/api-keys",
    },
    {
        "id": "moonshot-intl",
        "label": "Kimi（国际版）",
        "label_en": "Kimi (international)",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://api.moonshot.ai/v1",
        "models": [],
        "key_page": "https://platform.kimi.ai/console/api-keys",
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "label_en": "Zhipu GLM",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": [],
        "key_page": "https://open.bigmodel.cn/usercenter/apikeys",
    },
    {
        "id": "zhipu-intl",
        "label": "Z.ai GLM（国际版）",
        "label_en": "Z.ai GLM (international)",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://api.z.ai/api/paas/v4",
        "models": [],
        "key_page": "https://z.ai/manage-apikey/apikey-list",
    },
    {
        "id": "dashscope",
        "label": "阿里云百炼（通义，北京）",
        "label_en": "Alibaba Cloud Bailian (Qwen, Beijing)",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus"],
        "key_page": "https://bailian.console.aliyun.com/",
    },
    {
        "id": "dashscope-intl",
        "label": "阿里云百炼（通义，新加坡）",
        "label_en": "Alibaba Cloud Bailian (Qwen, Singapore)",
        "kind": "official",
        "protocol": "openai-compatible",
        "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus"],
        "key_page": "https://modelstudio.console.alibabacloud.com/",
    },
    {
        "id": "siliconflow",
        "label": "硅基流动",
        "label_en": "SiliconFlow (China)",
        "kind": "third_party",
        "protocol": "openai-compatible",
        "base_url": "https://api.siliconflow.cn/v1",
        "models": [],
        "key_page": "https://cloud.siliconflow.cn/account/ak",
    },
    {
        "id": "siliconflow-intl",
        "label": "SiliconFlow（国际版）",
        "label_en": "SiliconFlow (international)",
        "kind": "third_party",
        "protocol": "openai-compatible",
        "base_url": "https://api.siliconflow.com/v1",
        "models": [],
        "key_page": "https://cloud.siliconflow.com/account/ak",
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "kind": "third_party",
        "protocol": "openai-compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "models": [],
        "key_page": "https://openrouter.ai/keys",
    },
    {
        "id": "ollama",
        "label": "Ollama（本机）",
        "label_en": "Ollama (this machine)",
        "kind": "local",
        "protocol": "ollama",
        "base_url": "",
        "models": [],
        "key_page": "",
    },
    {
        "id": "lmstudio",
        "label": "LM Studio（本机）",
        "label_en": "LM Studio (this machine)",
        "kind": "local",
        "protocol": "lmstudio",
        "base_url": "",
        "models": [],
        "key_page": "",
    },
    {
        "id": "custom",
        "label": "自定义 / 中转站",
        "label_en": "Custom / relay",
        "kind": "third_party",
        "protocol": "openai-compatible",
        "base_url": "",
        "models": [],
        "key_page": "",
    },
)
PRESET_BY_ID = {preset["id"]: preset for preset in PRESETS}


def preset_label(preset: dict[str, Any]) -> str:
    """The preset's name for people, in the current language (design.md 9.74)."""
    return t(str(preset.get("label_en") or preset["label"]), str(preset["label"]))


def presets_for_people() -> list[dict[str, Any]]:
    """Every preset, its `label` in the current language (for the page)."""
    return [{**preset, "label": preset_label(preset)} for preset in PRESETS]


def preset_for(base_url: str) -> dict[str, Any] | None:
    """The preset whose address this is (same host and path start), or None."""
    url = base_url.rstrip("/").lower()
    for preset in PRESETS:
        known = str(preset["base_url"]).rstrip("/").lower()
        if known and (url == known or url.startswith(known + "/") or known.startswith(url + "/")):
            return preset
    return None
