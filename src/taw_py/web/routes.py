"""The chat page (agent.md 5.5): static files plus the read-mostly routes it calls.

The page is plain HTML, CSS and JavaScript modules with no build step and no
third-party code, served under a strict Content-Security-Policy. Every data
route needs the API token when one is set; only the static files do not.
"""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from fastapi.responses import Response

from taw_py.web.conversation_routes import mount_conversations
from taw_py.web.stream_routes import mount_stream
from taw_py.web.workbench_routes import mount_workbench

if TYPE_CHECKING:
    from taw_py.api import ApiSettings, TaskRunner

MEDIA = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}
ASSET = re.compile(r"^[a-z][a-z-]*\.(js|css)$")
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def _files() -> dict[str, str]:
    """Published path -> file name: the page at `/`, its scripts and styles under `/ui/`."""
    package = resources.files("taw_py.web")
    names = [item.name for item in package.iterdir() if ASSET.match(item.name)]
    return {"": "index.html", **{f"ui/{name}": name for name in sorted(names)}}


def _static(name: str) -> Response:
    body = resources.files("taw_py.web").joinpath(name).read_bytes()
    media_type = MEDIA[Path(name).suffix]
    return Response(body, media_type=f"{media_type}; charset=utf-8", headers=HEADERS)


def mount_ui(app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]) -> None:
    for published, name in _files().items():
        app.add_api_route(f"/{published}", lambda n=name: _static(n), methods=["GET"],
                          include_in_schema=False)  # fmt: skip
    mount_conversations(app, runner, settings, guarded)
    mount_stream(app, runner, guarded)
    mount_workbench(app, runner, settings, guarded)
