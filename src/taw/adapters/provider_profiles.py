"""Named provider profiles: several endpoints kept side by side, one in use (design.md 5.13).

Each profile is a complete set of provider settings in `~/.taw/providers/<name>.env`,
owner-only like `provider.env` because it may hold a key. Using one copies it into
`provider.env`, which every entry point already reads and the page already reloads,
so a switch takes effect without a restart. The copy carries `TAW_PROVIDER_PROFILE`:
while it does, `config.env` supplies no provider setting, so nothing of the previous
provider leaks into the new one. Environment variables still win, as everywhere.
A switch is checked by loading the settings first; it makes no network call.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from taw.adapters.config import (
    CLOUD_PROTOCOLS,
    LOCAL_PROTOCOLS,
    ProviderConfig,
    _read_env_file,
    load_provider_config,
    shared_config_path,
    shared_values,
)
from taw.adapters.provider_file import FIELDS, PROFILE, read_overlay, write_overlay
from taw.adapters.provider_ledger import forget, record_switch
from taw.env import home_path
from taw.i18n import t

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
SETTINGS = tuple(key for key in FIELDS if key != PROFILE)


class ProfileError(ValueError):
    """A profile name, file or switch that cannot be used; the message says why."""


@dataclass(frozen=True)
class ProfileSummary:
    name: str
    host: str
    protocol: str
    default_model: str
    models: tuple[str, ...]
    has_key: bool


def profiles_dir() -> Path:
    return home_path() / "providers"


def profile_path(name: str) -> Path:
    if not NAME.match(name):
        raise ProfileError(
            t(
                f"A profile name uses lowercase letters, digits, - and _, at most 32: {name!r}",
                f"档案名只能用小写字母、数字、- 和 _，最长 32 个：{name!r}",
            )
        )
    return profiles_dir() / f"{name}.env"


def names() -> list[str]:
    folder = profiles_dir()
    found = folder.glob("*.env") if folder.is_dir() else ()
    return sorted(path.stem for path in found if NAME.match(path.stem))


def read_profile(name: str) -> dict[str, str]:
    path = profile_path(name)
    if not path.is_file():
        raise ProfileError(t(f"No profile named {name}", f"没有叫 {name} 的档案"))
    return {key: value for key, value in read_overlay(path).items() if key in SETTINGS}


def save_profile(name: str, values: dict[str, str]) -> Path:
    """Write the profile, checked first: a profile that would not load is never stored."""
    path = profile_path(name)
    settings = {key: value for key, value in values.items() if key in SETTINGS and value}
    checked(name, settings)
    profiles_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    write_overlay({**settings, PROFILE: name}, path)
    return path


def remove_profile(name: str) -> None:
    path = profile_path(name)
    if not path.is_file():
        raise ProfileError(t(f"No profile named {name}", f"没有叫 {name} 的档案"))
    if name == active():
        raise ProfileError(
            t(
                "The profile in use cannot be removed: switch to another first",
                "正在用的档案不能删：先切换到别的档案",
            )
        )
    path.unlink()
    forget(name)


def write_profile(name: str, changes: dict[str, str | None], *, new: bool) -> None:
    """Create or change a profile from the page: None keeps a setting, "" clears it.

    A stored key stays unless a new one is given, but it is never carried to another
    address: changing the address of a cloud profile needs the key again. Changing the
    profile in use puts the change in force too; the caller reloads the models.
    """
    exists = profile_path(name).is_file()
    if new and exists:
        raise ProfileError(
            t(
                f"A profile named {name} exists already: pick another name or edit it",
                f"已经有叫 {name} 的档案，换个名字或去编辑它",
            )
        )
    if not new and not exists:
        raise ProfileError(t(f"No profile named {name}", f"没有叫 {name} 的档案"))
    values = read_profile(name) if exists else {}
    before = values.get("TAW_PROVIDER_BASE_URL", "")
    values.update({key: value.strip() for key, value in changes.items() if value is not None})
    local = values.get("TAW_MODEL_PROTOCOL") in LOCAL_PROTOCOLS
    moved = exists and values.get("TAW_PROVIDER_BASE_URL", "") != before
    if moved and not changes.get("TAW_API_KEY") and not local:
        raise ProfileError(
            t(
                "A new address needs the API key again: the old key is never sent to a new address",
                "换了地址要重新填 API Key：原来的密钥不会发往新地址",
            )
        )
    save_profile(name, values)
    if name == active():
        write_overlay({**read_profile(name), PROFILE: name})


def detail(name: str) -> dict[str, object]:
    """A profile's settings for the edit form; the key itself never leaves this module."""
    values, brief = read_profile(name), summary(name)
    limit = values.get("TAW_MODEL_CONTEXT_LIMIT_TOKENS", "")
    return {
        "name": name,
        "base_url": values.get("TAW_PROVIDER_BASE_URL", ""),
        "protocol": brief.protocol,
        "models": list(brief.models),
        "default_model": brief.default_model,
        "has_key": brief.has_key,
        "context_limit": int(limit) if limit.isdigit() else None,
    }


def use_profile(name: str, via: str = "terminal", *, record: bool = True) -> ProviderConfig:
    """Put the profile in force and note the switch; the caller reloads the models."""
    settings = read_profile(name)
    config = checked(name, settings)
    before = active()
    write_overlay({**settings, PROFILE: name})
    if record:
        record_switch(before, name, via)
    return config


def checked(name: str, settings: dict[str, str]) -> ProviderConfig:
    try:
        return load_provider_config(overlay={**settings, PROFILE: name}, use_env=False)
    except ValueError as error:
        raise ProfileError(
            t(
                f"Profile {name} has missing or wrong settings: {error}",
                f"档案 {name} 的设置不完整或不对：{error}",
            )
        ) from error


def current_settings() -> dict[str, str]:
    """The provider settings in force now, from wherever each one comes."""
    overlay = read_overlay()
    shared = shared_values(_read_env_file(shared_config_path()), overlay)
    found = {
        key: os.environ.get(key) or overlay.get(key) or shared.get(key, "") for key in SETTINGS
    }
    return {key: value for key, value in found.items() if value}


def active() -> str:
    """The profile in force, or '' when none is."""
    return read_overlay().get(PROFILE, "")


def edited(name: str) -> bool:
    """True when provider.env no longer matches the profile it came from (changed on the page)."""
    overlay = {key: value for key, value in read_overlay().items() if key in SETTINGS and value}
    try:
        return overlay != read_profile(name)
    except ProfileError:
        return True


def summary(name: str) -> ProfileSummary:
    values = read_profile(name)
    models = tuple(m.strip() for m in values.get("TAW_MODELS", "").split(",") if m.strip())
    default = values.get("TAW_HARNESS_MODEL") or values.get("TAW_MODEL") or (models[:1] or ("",))[0]
    url = values.get("TAW_PROVIDER_BASE_URL", "")
    return ProfileSummary(
        name=name,
        host=urlsplit(url).hostname or url or _default_host(values.get("TAW_MODEL_PROTOCOL", "")),
        protocol=values.get("TAW_MODEL_PROTOCOL") or "openai-compatible",
        default_model=default,
        models=models or ((default,) if default else ()),
        has_key=bool(values.get("TAW_API_KEY")),
    )


def _default_host(protocol: str) -> str:
    """Where a profile without an address goes: its protocol's own default."""
    protocol = "anthropic-native" if protocol == "anthropic" else protocol
    url = {**LOCAL_PROTOCOLS, **CLOUD_PROTOCOLS}.get(protocol, "")
    if not url:
        return t("(no address)", "（未填地址）")
    return f"{urlsplit(url).hostname}" + t(" (default)", "（默认）")
