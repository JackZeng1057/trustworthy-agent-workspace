"""Settings the page may change: MCP servers and the model provider (design.md 5.13).

Changing them can start programs and send the API key somewhere, so every
change passes a stricter gate than other routes: `TAW_WEB_CONFIG=off` turns
it off; without an access token the request must come to a loopback host name
(no DNS rebinding); any `Origin` must be this server. The key is write-only, and
pointing the provider at a different address requires typing the key again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.adapters.config import LOCAL_PROTOCOLS, LOOPBACK_HOSTS, load_provider_config
from taw.adapters.mcp_config import (
    NAME,
    McpConfigRefused,
    config_path,
    put_server,
    read_servers,
    remove_server,
)
from taw.adapters.provider_file import overlay_path, overridden, read_overlay, write_overlay
from taw.env import env
from taw.i18n import t
from taw.web.identity import requiring
from taw.web.profile_routes import mount_profiles

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

SERVER = PathParam(pattern=NAME)


class ServerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: str = Field(min_length=1, max_length=1_000)
    args: list[str] = Field(default=[], max_length=32)
    read_only: bool = False


class ProviderRequest(BaseModel):
    """Omitted fields keep their value; the key is never sent back."""

    model_config = ConfigDict(extra="forbid")

    base_url: str | None = Field(default=None, max_length=500)
    protocol: str | None = Field(
        default=None, pattern=r"^(openai-compatible|ollama|lmstudio|anthropic-native)$"
    )
    api_key: str | None = Field(default=None, max_length=500)
    models: list[str] | None = Field(default=None, max_length=20)
    default_model: str | None = Field(default=None, max_length=200)
    context_limit: int | None = Field(default=None, ge=1_000, le=10_000_000)
    without_tools: list[str] | None = Field(default=None, max_length=20)
    with_images: list[str] | None = Field(default=None, max_length=20)
    with_documents: list[str] | None = Field(default=None, max_length=20)


def _gate(settings: ApiSettings, runner: TaskRunner) -> Any:
    def check(host: str = Header(default=""), origin: str | None = Header(default=None)) -> None:
        if env("WEB_CONFIG", "").strip().lower() == "off":
            raise HTTPException(
                403, t("Changing settings from the page is turned off", "已关闭从网页修改设置")
            )
        name = urlsplit(f"//{host}").hostname or ""
        tokens = settings.token is not None or runner.runtime.enterprise is not None
        if not tokens and name not in LOOPBACK_HOSTS:
            raise HTTPException(
                403,
                t(
                    "Without an access token, settings change only on localhost",
                    "没有访问令牌时，只能在本机（localhost）修改设置",
                ),
            )
        if origin is not None and urlsplit(origin).netloc != host:
            raise HTTPException(
                403,
                t(
                    "Settings change only from this server's own page",
                    "只能在这个服务自己的页面上修改设置",
                ),
            )

    return Depends(check)


def mount_config(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    changing = [
        *guarded,
        _gate(settings, runner),
        requiring(runner, "organization:admin", "settings"),
    ]  # design.md 5.22.1
    _mount_mcp(app, runner, guarded, changing)
    _mount_provider(app, runner, guarded, changing)
    mount_profiles(app, runner, guarded, changing)


def _mount_mcp(app: FastAPI, runner: TaskRunner, guarded: list[Any], changing: list[Any]) -> None:
    def view() -> dict[str, Any]:
        live = runner.runtime.mcp.servers if runner.runtime.mcp else {}
        servers = [
            {
                "name": name,
                "command": spec.get("command", ""),
                "args": len(spec.get("args", [])),
                "read_only": bool(spec.get("read_only")),
                "tools": live.get(name, {}).get("tools", []),
                "error": live.get(name, {}).get("error"),
                "connected": name in live and not live[name].get("error"),
            }
            for name, spec in read_servers().items()
        ]
        return {"file": str(config_path()), "servers": servers}

    def reload() -> dict[str, Any]:
        runner.runtime.reload_mcp()
        return view()

    @app.get("/ui/config/mcp", dependencies=guarded)
    def listing() -> dict[str, Any]:
        return view()

    @app.put("/ui/config/mcp/{name}", dependencies=changing)
    def put(request: ServerRequest, name: str = SERVER) -> dict[str, Any]:
        try:
            put_server(name, request.command, request.args, request.read_only)
        except McpConfigRefused as error:
            raise HTTPException(400, str(error)) from error
        return reload()

    @app.delete("/ui/config/mcp/{name}", dependencies=changing)
    def delete(name: str = SERVER) -> dict[str, Any]:
        try:
            remove_server(name)
        except McpConfigRefused as error:
            raise HTTPException(404, str(error)) from error
        return reload()


def _provider_view(runner: TaskRunner) -> dict[str, Any]:
    fabric, overlay = runner.runtime.fabric, read_overlay()
    model = fabric.adapter(fabric.default_model)
    return {
        "configured": runner.runtime.configured,
        "base_url": getattr(model, "base_url", ""),
        "default_model": fabric.default_model,
        "models": [
            p.model_dump(
                include={
                    "id",
                    "context_limit_tokens",
                    "tool_calling",
                    "images",
                    "documents",
                    "location",
                }
            )
            for p in fabric.profiles()
        ],
        "key_saved_here": bool(overlay.get("TAW_API_KEY")),
        "file": str(overlay_path()),
        "overridden": overridden(),
    }


def _merged(request: ProviderRequest, current_url: str) -> dict[str, str]:
    values = read_overlay()
    pairs = {
        "TAW_PROVIDER_BASE_URL": request.base_url,
        "TAW_MODEL_PROTOCOL": request.protocol,
        "TAW_API_KEY": request.api_key,
        "TAW_MODEL": request.default_model,
        "TAW_HARNESS_MODEL": request.default_model,
        "TAW_MODELS": ",".join(request.models) if request.models is not None else None,
        "TAW_MODEL_CONTEXT_LIMIT_TOKENS": str(request.context_limit)
        if request.context_limit
        else None,
        "TAW_MODELS_WITHOUT_TOOLS": ",".join(request.without_tools)
        if request.without_tools is not None
        else None,
        "TAW_MODELS_WITH_IMAGES": ",".join(request.with_images)
        if request.with_images is not None
        else None,
        "TAW_MODELS_WITH_DOCUMENTS": ",".join(request.with_documents)
        if request.with_documents is not None
        else None,
    }
    values.update({key: value.strip() for key, value in pairs.items() if value is not None})
    moved = request.base_url is not None and request.base_url.strip() != current_url
    local = values.get("TAW_MODEL_PROTOCOL") in LOCAL_PROTOCOLS
    if moved and not request.api_key and not local:
        raise HTTPException(
            400, t("A new Base URL needs the API key again", "换 Base URL 时要重新填 API Key")
        )
    return values


def _mount_provider(
    app: FastAPI, runner: TaskRunner, guarded: list[Any], changing: list[Any]
) -> None:
    @app.get("/ui/config/provider", dependencies=guarded)
    def show() -> dict[str, Any]:
        return _provider_view(runner)

    @app.put("/ui/config/provider", dependencies=changing)
    def save(request: ProviderRequest) -> dict[str, Any]:
        if not runner.runtime.configured:
            raise HTTPException(
                409,
                t(
                    "This server runs on models handed in by code",
                    "这个服务用的是代码里直接传入的模型，不能在页面上改",
                ),
            )
        current = getattr(runner.runtime.deps.model, "base_url", "")
        values = _merged(request, current)
        try:
            load_provider_config(overlay=values)  # refuse what would not load
            runner.runtime.swap_provider(lambda: write_overlay(values))
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return _provider_view(runner)
