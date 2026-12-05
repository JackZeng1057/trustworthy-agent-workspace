"""Provider profiles on the page (design.md 5.13): add, edit, check, switch, remove.

Changing ones pass the same gate as the provider settings (config_routes.py): a switch
sends the key to another address. No route returns a key. Switching, or editing the
profile in use, reloads the models at once. A check makes real, paid calls.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.adapters.provider_file import restore_overlay, snapshot_overlay
from taw.adapters.provider_keys import addresses, confirm, guess
from taw.adapters.provider_ledger import record_switch
from taw.adapters.provider_presets import PRESET_BY_ID, preset_label, presets_for_people
from taw.adapters.provider_profiles import (
    NAME,
    ProfileError,
    active,
    current_settings,
    detail,
    profile_path,
    remove_profile,
    save_profile,
    use_profile,
    write_profile,
)
from taw.i18n import t
from taw.models.profile_check import check_profile
from taw.web.profile_views import profiles_view

if TYPE_CHECKING:
    from collections.abc import Callable

    from taw.web.runner import TaskRunner

PROFILE_NAME = PathParam(pattern=NAME.pattern)
PROTOCOL = r"^(openai-compatible|ollama|lmstudio|anthropic-native)$"


class ProfileRequest(BaseModel):
    """A profile's fields from the form. Omitted fields keep their value; so does an empty key."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, pattern=NAME.pattern)
    base_url: str | None = Field(default=None, max_length=500)
    protocol: str | None = Field(default=None, pattern=PROTOCOL)
    api_key: str | None = Field(default=None, max_length=500)
    models: list[str] | None = Field(default=None, max_length=20)
    default_model: str | None = Field(default=None, max_length=200)
    context_limit: int | None = Field(default=None, ge=1_000, le=10_000_000)

    def changes(self) -> dict[str, str | None]:
        listed = ",".join(m.strip() for m in self.models if m.strip()) if self.models else None
        return {
            "TAW_PROVIDER_BASE_URL": self.base_url,
            "TAW_MODEL_PROTOCOL": self.protocol,
            "TAW_API_KEY": self.api_key or None,
            "TAW_MODELS": listed,
            "TAW_MODEL": self.default_model,
            "TAW_HARNESS_MODEL": self.default_model,
            "TAW_MODEL_CONTEXT_LIMIT_TOKENS": str(self.context_limit)
            if self.context_limit
            else None,
        }


class IdentifyRequest(BaseModel):
    """A key to tell the maker of. `check` sends it to the candidates' free model lists."""

    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=8, max_length=500)
    check: bool = False


def identify_view(request: IdentifyRequest) -> dict[str, Any]:
    """Who the key belongs to (design.md 9.58); never the key itself. Unchecked, only its
    shape is read; checked, the first candidate that accepts it and its model list."""
    found = guess(request.api_key)
    listed = [{"id": c, "label": preset_label(PRESET_BY_ID[c])} for c in found.candidates]
    view: dict[str, Any] = {
        "candidates": listed,
        "certain": found.certain,
        "addresses": addresses(found.candidates),
        "found": None,
    }
    if request.check and found.candidates:
        result = confirm(request.api_key, found.candidates)
        if result:
            preset = PRESET_BY_ID[result.preset]
            view["found"] = {
                "preset": result.preset,
                "base_url": result.base_url,
                "protocol": preset["protocol"],
                "models": list(result.models[:200]),
                "tried": list(result.tried),
            }
    return view


def mount_profiles(
    app: FastAPI, runner: TaskRunner, guarded: list[Any], changing: list[Any]
) -> None:
    _mount_reading(app, runner, guarded)
    _mount_changing(app, runner, changing)


def _mount_reading(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    @app.get("/ui/config/providers", dependencies=guarded)
    def listing() -> dict[str, Any]:
        return profiles_view(runner.runtime.deps.store)

    @app.get("/ui/config/provider-presets", dependencies=guarded)
    def presets() -> list[dict[str, Any]]:
        return presets_for_people()

    @app.get("/ui/config/providers/{name}", dependencies=guarded)
    def show(name: str = PROFILE_NAME) -> dict[str, Any]:
        try:
            return detail(name)
        except ProfileError as error:
            raise HTTPException(404, str(error)) from error


def _mount_changing(app: FastAPI, runner: TaskRunner, changing: list[Any]) -> None:
    def changed(change: Callable[[], object]) -> dict[str, Any]:
        _apply(change)
        return profiles_view(runner.runtime.deps.store)

    @app.post("/ui/config/provider-identify", dependencies=changing)
    def identify(request: IdentifyRequest) -> dict[str, Any]:
        """A checked identify sends the key out, so it passes the changing gate."""
        return identify_view(request)

    @app.post("/ui/config/providers", dependencies=changing)
    def create(request: ProfileRequest) -> dict[str, Any]:
        name = request.name or ""  # an empty name is refused with the naming rule
        return changed(lambda: write_profile(name, request.changes(), new=True))

    @app.patch("/ui/config/providers/{name}", dependencies=changing)
    def edit(request: ProfileRequest, name: str = PROFILE_NAME) -> dict[str, Any]:
        if name != active():
            return changed(lambda: write_profile(name, request.changes(), new=False))
        return _swap_edit(runner, name, request.changes())

    @app.put("/ui/config/providers/{name}", dependencies=changing)
    def keep(name: str = PROFILE_NAME) -> dict[str, Any]:
        """Keep the settings in force under this name (replacing a profile of that name)."""
        return changed(lambda: save_profile(name, current_settings()))

    @app.post("/ui/config/providers/{name}/use", dependencies=changing)
    def use(name: str = PROFILE_NAME) -> dict[str, Any]:
        return _swap_use(runner, name)

    @app.post("/ui/config/providers/{name}/check", dependencies=changing)
    def check(name: str = PROFILE_NAME) -> dict[str, Any]:
        """Real calls on the profile's default model (about 10k input tokens)."""
        return changed(lambda: check_profile(name))

    @app.delete("/ui/config/providers/{name}", dependencies=changing)
    def remove(name: str = PROFILE_NAME) -> dict[str, Any]:
        return changed(lambda: remove_profile(name))


def _swap_use(runner: TaskRunner, name: str) -> dict[str, Any]:
    """Switch profiles under the runtime lock; roll back provider.env if reload fails."""
    _configured(runner)
    before = active()
    _apply(lambda: runner.runtime.swap_provider(lambda: use_profile(name, via="web", record=False)))
    record_switch(before, name, "web")
    return profiles_view(runner.runtime.deps.store)


def _swap_edit(runner: TaskRunner, name: str, changes: dict[str, str | None]) -> dict[str, Any]:
    """Edit the active profile under the runtime lock; roll back both files if reload fails."""
    _configured(runner)
    path = profile_path(name)
    saved_profile = snapshot_overlay(path)

    def run() -> None:
        try:
            runner.runtime.swap_provider(lambda: write_profile(name, changes, new=False))
        except Exception:
            restore_overlay(saved_profile, path)
            raise

    _apply(run)
    return profiles_view(runner.runtime.deps.store)


def _configured(runner: TaskRunner) -> None:
    if not runner.runtime.configured:
        raise HTTPException(
            409,
            t(
                "This server runs on models handed in by code",
                "这个服务用的是代码里直接传入的模型，不能在页面上改",
            ),
        )


def _apply(change: Callable[[], object]) -> None:
    try:
        change()
    except ProfileError as error:
        raise HTTPException(400, str(error)) from error
    except ValueError as error:
        raise HTTPException(
            400,
            t(
                f"The models did not reload; the previous settings are back: {error}",
                f"模型没能重新加载，已恢复原配置：{error}",
            ),
        ) from error
