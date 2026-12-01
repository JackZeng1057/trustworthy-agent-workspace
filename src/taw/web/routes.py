"""The web page (design.md 5.5, 5.24): the built files plus the read-mostly routes it calls.

The page is a Vue 3 app built by Vite from `web/` into `static/` (committed, so
users need no Node): `/` is its index.html, `/assets/<hashed name>` its script
and styles. Served under a strict Content-Security-Policy. Every data route
needs the API token when one is set; only the static files do not.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from fastapi.responses import Response

from taw.web.conversation_routes import mount_conversations
from taw.web.stream_routes import mount_stream
from taw.web.workbench_routes import mount_workbench

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

MEDIA = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}
ASSET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(js|css)$")
STATIC = "static"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def _files() -> dict[str, str]:
    """Published path -> file under static/: the page at `/`, its built assets under `/assets/`."""
    built = resources.files("taw.web").joinpath(STATIC)
    assets = built.joinpath("assets")
    found = assets.iterdir() if assets.is_dir() else []
    names = [item.name for item in found if ASSET.match(item.name)]
    return {"": "index.html", **{f"assets/{name}": f"assets/{name}" for name in sorted(names)}}


def _static(name: str) -> Response:
    body = resources.files("taw.web").joinpath(STATIC).joinpath(name).read_bytes()
    media_type = MEDIA[Path(name).suffix]
    return Response(body, media_type=f"{media_type}; charset=utf-8", headers=HEADERS)


def _serving(name: str) -> Callable[[], Response]:
    """A handler with no parameters: FastAPI turns a handler's parameters, defaults included,
    into query parameters, so `lambda n=name` let `/?n=/any/file.html` choose the file."""

    def serve() -> Response:
        return _static(name)

    return serve


def mount_ui(app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]) -> None:
    for published, name in _files().items():
        app.add_api_route(f"/{published}", _serving(name), methods=["GET"],
                          include_in_schema=False)  # fmt: skip
    mount_conversations(app, runner, settings, guarded)
    mount_stream(app, runner, guarded)
    mount_workbench(app, runner, settings, guarded)
