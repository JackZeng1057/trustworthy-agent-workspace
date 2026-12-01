"""Provider configuration from the environment or `~/.taw/config.env` (design.md 5.8, 7).

Shares the TAW file so both editions use one locally stored key. The key is
returned to the caller only; it is never logged or written to events. One
provider endpoint may serve several models (`TAW_MODELS`); settings that differ
per model use `model=value` pairs, as in TAW.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from taw.adapters.provider_file import FIELDS, PROFILE, read_overlay

DEFAULT_CONFIG = Path.home() / ".taw" / "config.env"
DEFAULT_CONTEXT_LIMIT = 128_000
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# protocol -> default base URL. Local runtimes are reached through their OpenAI-compatible
# endpoints and need no key.
LOCAL_PROTOCOLS = {
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
}
_ALIASES = {"ollama-native": "ollama", "lmstudio-native": "lmstudio", "": "openai-compatible",
            "anthropic": "anthropic-native"}  # fmt: skip
# Cloud protocols other than OpenAI-compatible, and their default base URLs (design.md 5.21).
CLOUD_PROTOCOLS = {"anthropic-native": "https://api.anthropic.com"}


class ProviderConfigError(ValueError):
    """The provider settings cannot start a model: one is missing, unknown or inconsistent."""


LOCAL_KEY = "local-runtime"


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    api_key: str
    # The default model; "" only for a local runtime whose models are still to be discovered.
    model: str
    context_limit_tokens: int = DEFAULT_CONTEXT_LIMIT
    protocol: str = "openai-compatible"
    # Every model tasks may use, the default included; empty means discover (local only).
    models: tuple[str, ...] = ()
    context_limits: dict[str, int] = field(default_factory=dict)
    without_tools: frozenset[str] = frozenset()
    with_images: frozenset[str] = frozenset()
    with_documents: frozenset[str] = frozenset()
    # How long Anthropic keeps the prompt cache: "5m" or "1h" (design.md 5.21).
    cache_ttl: str = "5m"
    priced: frozenset[str] = frozenset()
    # Tried again on this model when an answer fails its checks (design.md 9.39); "" = never.
    escalation_model: str = ""
    # "on" / "off" asks the maker to think or not (TAW_THINKING, design.md 9.58); "" = its default.
    thinking: str = ""

    def __repr__(self) -> str:  # keep the key out of tracebacks and logs
        return f"ProviderConfig(base_url={self.base_url!r}, model={self.model!r}, api_key=***)"

    @property
    def local(self) -> bool:
        return urlsplit(self.base_url).hostname in LOOPBACK_HOSTS

    def limit_for(self, model: str) -> int:
        return self.context_limits.get(model, self.context_limit_tokens)


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def _names(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name.strip() for name in text.split(",") if name.strip()))


def _limits(text: str) -> tuple[int, dict[str, int]]:
    """`128000` for every model, or `a=64000,b=128000` per model."""
    if "=" not in text:
        return int(text), {}
    pairs = (item.split("=", 1) for item in text.split(",") if "=" in item)
    return DEFAULT_CONTEXT_LIMIT, {name.strip(): int(value) for name, value in pairs}


def _lookup(
    path: Path | None, overlay: dict[str, str] | None, use_env: bool
) -> tuple[dict[str, str], dict[str, str]]:
    active_overlay = ({} if path else read_overlay()) if overlay is None else overlay
    file_values = shared_values(_read_env_file(path or shared_config_path()), active_overlay)
    env_values = dict(os.environ) if use_env else {}
    return {
        **file_values,
        **active_overlay,
        **{k: v for k, v in env_values.items() if v},
    }, file_values


def load_provider_config(
    path: Path | None = None,
    overlay: dict[str, str] | None = None,
    *,
    use_env: bool = True,
) -> ProviderConfig:
    """Env wins, then `provider.env`, then `config.env`; `use_env=False` ignores process env."""
    merged, _ = _lookup(path, overlay, use_env)

    def get(name: str, default: str = "") -> str:
        return merged.get(name) or default

    def need(name: str, default: str = "") -> str:
        value = get(name, default)
        if not value:
            raise ProviderConfigError(f"Missing provider setting: {name}")
        return value

    named = get("TAW_MODEL_PROTOCOL").strip().lower()
    protocol = _ALIASES.get(named, named)
    if protocol not in {"openai-compatible", *LOCAL_PROTOCOLS, *CLOUD_PROTOCOLS}:
        raise ProviderConfigError(f"Unsupported TAW_MODEL_PROTOCOL: {named} (see design.md 5.8)")
    local = protocol in LOCAL_PROTOCOLS
    models = _names(get("TAW_MODELS"))
    default = get("TAW_HARNESS_MODEL") or get("TAW_MODEL") or (models[0] if models else "")
    if not default and not local:
        raise ProviderConfigError("Missing provider setting: TAW_MODEL")
    if models and default not in models:
        raise ProviderConfigError(f"TAW_MODEL ({default}) must be one of TAW_MODELS")
    limit, limits = _limits(get("TAW_MODEL_CONTEXT_LIMIT_TOKENS", str(DEFAULT_CONTEXT_LIMIT)))
    return ProviderConfig(
        base_url=need(
            "TAW_PROVIDER_BASE_URL", {**LOCAL_PROTOCOLS, **CLOUD_PROTOCOLS}.get(protocol, "")
        ),
        api_key=need("TAW_API_KEY", LOCAL_KEY if local else ""),
        model=default,
        context_limit_tokens=limit,
        protocol=protocol,
        models=models or ((default,) if default else ()),
        context_limits=limits,
        without_tools=frozenset(_names(get("TAW_MODELS_WITHOUT_TOOLS"))),
        with_images=frozenset(_names(get("TAW_MODELS_WITH_IMAGES"))),
        with_documents=frozenset(_names(get("TAW_MODELS_WITH_DOCUMENTS"))),
        cache_ttl=get("TAW_ANTHROPIC_CACHE_TTL", "5m").strip(),
        priced=frozenset(item.split("=", 1)[0].strip() for item in _names(get("TAW_MODEL_PRICES"))),
        escalation_model=_escalation(get("TAW_ESCALATION_MODEL"), models or (default,)),
        thinking=_thinking(get("TAW_THINKING")),
    )


def _thinking(value: str) -> str:
    named = value.strip().lower()
    if named not in ("", "on", "off"):
        raise ProviderConfigError(f"TAW_THINKING must be on, off or empty, not {value!r}")
    return named


def _escalation(name: str, models: tuple[str, ...]) -> str:
    """Only a model in TAW_MODELS: one dropped from the list on the page stops escalation
    instead of stopping TAW from starting."""
    name = name.strip()
    return name if name in models else ""


def setting(name: str) -> str:
    """One setting outside the provider block, looked up the same way: process environment,
    then `~/.taw/provider.env`, then `~/.taw/config.env` (design.md 5.13, 5.15)."""
    overlay = read_overlay()
    file_values = shared_values(_read_env_file(shared_config_path()), overlay)
    return os.environ.get(name) or overlay.get(name) or file_values.get(name) or ""


def shared_config_path() -> Path:
    return Path(os.environ.get("TAW_CONFIG_PATH", DEFAULT_CONFIG))


def shared_values(file_values: dict[str, str], overlay: dict[str, str]) -> dict[str, str]:
    """What config.env may still supply: no provider setting while a profile is in use, so a
    profile without, say, TAW_HARNESS_MODEL never picks up another provider's model."""
    if not overlay.get(PROFILE):
        return file_values
    return {key: value for key, value in file_values.items() if key not in FIELDS}
