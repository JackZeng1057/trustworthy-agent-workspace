"""The page's language for one request (design.md 9.74): `X-TAW-Lang`, or `?lang=` where a
header cannot be sent (an EventSource); without either, the server's own language holds."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

from taw.i18n import normalize, using


class RequestLanguage:
    """ASGI middleware: errors and labels the server writes come back in the page's language."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        given = headers.get(b"x-taw-lang", b"").decode("latin-1")
        if not given:
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            given = (query.get("lang") or [""])[0]
        with using(normalize(given)):
            await self.app(scope, receive, send)
