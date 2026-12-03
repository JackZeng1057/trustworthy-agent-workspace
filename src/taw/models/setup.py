"""Building the model fabric from provider configuration (design.md 5.8)."""

from __future__ import annotations

from openai import OpenAI

from taw.adapters.anthropic_native import AnthropicModel
from taw.adapters.config import LOCAL_PROTOCOLS, ProviderConfig
from taw.adapters.openai_compatible import CALL_DEADLINE_S, OpenAICompatibleModel
from taw.adapters.provider_profiles import ProfileError, checked, read_profile
from taw.adapters.provider_profiles import names as profile_names
from taw.domain.events import ModelAdapter
from taw.domain.models import Location, ModelProfile, ObservationStore
from taw.env import env
from taw.models.fabric import ModelFabric

DISCOVERY_TIMEOUT_S = 10.0


def discover(config: ProviderConfig) -> tuple[str, ...]:
    """Ask a local runtime which models it serves; the first becomes the default."""
    client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=DISCOVERY_TIMEOUT_S)
    try:
        found = tuple(sorted(model.id for model in client.models.list()))
    except Exception as error:
        raise ValueError(f"Could not list models at {config.base_url}: {error}") from error
    if not found:
        raise ValueError(f"{config.base_url} serves no models")
    return found


def from_config(config: ProviderConfig, store: ObservationStore | None) -> ModelFabric:
    """One adapter and one profile per configured model, all on the same endpoint."""
    models = config.models or discover(config)
    default = config.model or models[0]
    location: Location = "local" if config.local else "cloud"
    adapters: dict[str, ModelAdapter] = {}
    profiles: dict[str, ModelProfile] = {}
    native = config.protocol == "anthropic-native"  # reads images and PDFs (design.md 5.21)
    for name in models:
        adapters[name] = _adapter(config, name)
        profiles[name] = ModelProfile(
            id=name,
            protocol=config.protocol,
            location=location,
            context_limit_tokens=config.limit_for(name),
            tool_calling="unsupported" if name in config.without_tools else "supported",
            images="supported" if native or name in config.with_images else "unsupported",
            documents="supported" if native or name in config.with_documents else "unsupported",
            pricing_known=name in config.priced,
        )
    fabric = ModelFabric(adapters, profiles, default, store)
    fabric.escalation_model = config.escalation_model
    if fallback_enabled():
        _add_standby(fabric, config)
    return fabric


def fallback_enabled() -> bool:
    """`TAW_PROVIDER_FALLBACK=off`: a provider out of balance fails the task (design.md 9.64)."""
    return env("PROVIDER_FALLBACK", "on").strip().lower() not in {"off", "0", "false", "no"}


def _add_standby(fabric: ModelFabric, current: ProviderConfig) -> None:
    """Every other saved profile with a key lends its default model as a standby, in name
    order. A profile that needs a local runtime to list its models is left out: asking would
    slow every start, and a local model has no balance to run out of."""
    for name in profile_names():
        try:
            config = checked(name, read_profile(name))
        except ProfileError:
            continue  # incomplete: `taw provider show` says what is missing
        same = (config.base_url, config.api_key) == (current.base_url, current.api_key)
        model = config.model or (config.models[:1] or ("",))[0]
        if same or not config.api_key or not model or config.local:
            continue
        fabric.add_standby(
            _adapter(config, model),
            ModelProfile(
                id=model,
                protocol=config.protocol,
                provider=name,
                context_limit_tokens=config.limit_for(model),
                tool_calling="unsupported" if model in config.without_tools else "supported",
                images="supported" if model in config.with_images else "unsupported",
                documents="supported" if model in config.with_documents else "unsupported",
            ),
        )


def _adapter(config: ProviderConfig, name: str) -> ModelAdapter:
    limit = config.limit_for(name)
    if config.protocol == "anthropic-native":
        return AnthropicModel(
            base_url=config.base_url,
            api_key=config.api_key,
            model=name,
            context_limit_tokens=limit,
            cache_ttl=config.cache_ttl,
        )
    # A local runtime reads a long prompt before its first byte: an M1 with 8 GB took about
    # 6 minutes for TAW's 7k-token start (design.md 9.54), far past the 120 s read timeout.
    # Only the whole-call deadline bounds it there.
    wait = CALL_DEADLINE_S if config.protocol in LOCAL_PROTOCOLS else 120.0
    return OpenAICompatibleModel(
        base_url=config.base_url,
        api_key=config.api_key,
        model=name,
        context_limit_tokens=limit,
        timeout_s=wait,
        thinking=config.thinking,
    )


def from_adapters(models: tuple[ModelAdapter, ...], store: ObservationStore | None) -> ModelFabric:
    """A fabric over ready-made adapters, the first being the default (tests, demos)."""
    adapters = {model.model_id: model for model in models}
    profiles = {
        model.model_id: ModelProfile(
            id=model.model_id,
            context_limit_tokens=model.context_limit_tokens,
            location=getattr(model, "location", "cloud"),
            tool_calling=getattr(model, "tool_calling", "supported"),
            images=getattr(model, "images", "unsupported"),
            documents=getattr(model, "documents", "unsupported"),
        )
        for model in models
    }
    return ModelFabric(adapters, profiles, models[0].model_id, store)


def route_location() -> Location | None:
    """`TAW_ROUTE_LOCATION=local|cloud` keeps tasks on models of that kind only."""
    value = env("ROUTE_LOCATION", "").strip().lower()
    return "local" if value == "local" else "cloud" if value == "cloud" else None
