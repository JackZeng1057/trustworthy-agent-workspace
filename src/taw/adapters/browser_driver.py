"""The browser driver: a program on this machine that runs approved plans (design.md 5.16).

Ported from TAW (TypeScript)'s `HttpBrowserInteractionDriver`. TAW does not start or ship a
browser; it posts a plan as JSON to a driver listening on loopback HTTP and reads
back where the page ended up. The endpoint must be loopback and credential-free,
redirects are refused, and the answer is size-capped and checked before use.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from taw.domain.browser import BrowserPlan, BrowserPolicy, BrowserRefused, PageView

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
TIMEOUT_S = 30.0
MAX_ANSWER_BYTES = 1_048_576
Setting = Callable[[str], str]


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None  # a redirect is answered as an error, never followed


_OPENER = urllib.request.build_opener(_NoRedirects, urllib.request.ProxyHandler({}))


class HttpBrowserDriver:
    def __init__(self, endpoint: str, token: str = "") -> None:
        parts = urlsplit(endpoint)
        if (
            parts.scheme != "http"
            or parts.hostname not in LOOPBACK
            or parts.username
            or parts.password
        ):
            raise BrowserRefused("Browser driver must be credential-free loopback HTTP")
        self.endpoint, self._token = endpoint, token

    def run(self, plan: BrowserPlan) -> PageView:
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        body = json.dumps(plan.model_dump(mode="json")).encode()
        request = urllib.request.Request(self.endpoint, body, headers, method="POST")  # noqa: S310
        try:
            with _OPENER.open(request, timeout=TIMEOUT_S) as response:
                raw = response.read(MAX_ANSWER_BYTES + 1)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise BrowserRefused(f"Browser driver failed: {error}", "driver") from error
        if len(raw) > MAX_ANSWER_BYTES:
            raise BrowserRefused("Browser driver answered with more than 1 MB", "driver")
        try:
            return PageView.model_validate_json(raw)
        except ValidationError as error:
            raise BrowserRefused("Browser driver returned an invalid result", "driver") from error


@dataclass(frozen=True)
class Browser:
    """The policy and driver in use; either may be missing, and `reason` says why."""

    policy: BrowserPolicy | None
    driver: HttpBrowserDriver | None
    reason: str

    @property
    def ready(self) -> bool:
        return self.policy is not None and self.driver is not None

    def run(self, plan: BrowserPlan) -> PageView:
        """Run a plan already evaluated or authorized; the page it ends on must be allowed too."""
        if self.policy is None or self.driver is None:
            raise BrowserRefused(self.reason, "driver")
        view = self.driver.run(plan)
        try:
            self.policy.allowed_url(view.final_url)
        except BrowserRefused as error:
            raise BrowserRefused(
                f"Driver ended on a page that is not allowed: {error}", "driver"
            ) from error
        return view


def choose_browser(setting: Setting) -> Browser:
    """`TAW_BROWSER_ALLOWED_ORIGINS` (comma-separated) and `TAW_BROWSER_DRIVER_URL`, as in TAW."""
    origins = tuple(
        o.strip() for o in setting("TAW_BROWSER_ALLOWED_ORIGINS").split(",") if o.strip()
    )
    try:
        policy = BrowserPolicy(origins) if origins else None
    except BrowserRefused as error:
        return Browser(None, None, f"TAW_BROWSER_ALLOWED_ORIGINS: {error}")
    endpoint = setting("TAW_BROWSER_DRIVER_URL").strip()
    try:
        driver = (
            HttpBrowserDriver(endpoint, setting("TAW_BROWSER_DRIVER_TOKEN").strip())
            if endpoint
            else None
        )
    except BrowserRefused as error:
        return Browser(policy, None, f"TAW_BROWSER_DRIVER_URL: {error}")
    wanted = (("TAW_BROWSER_ALLOWED_ORIGINS", policy), ("TAW_BROWSER_DRIVER_URL", driver))
    missing = [name for name, value in wanted if value is None]
    reason = f"set {' and '.join(missing)}" if missing else "driver configured"
    return Browser(policy, driver, reason)
