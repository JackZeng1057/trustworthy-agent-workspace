"""Controlled browser: what a plan may do, and who must approve it (design.md 5.16).

Ported from TAW's `BrowserInteractionPolicy`. Every address in a plan, and the
page the driver ends on, must belong to an allowlisted origin and carry no user
name or password. A plan that only looks at a page runs without asking; one
that navigates, clicks, selects, fills or downloads needs a person's approval,
bound to the plan's hash with a one-time nonce. Fields that look like
passwords, payment details or codes are never filled.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

MAX_ACTIONS = 20
CHALLENGE_TTL_S = 600.0
ROLES = frozenset({"button", "link", "textbox", "checkbox", "combobox"})
_SENSITIVE = re.compile(
    r"password|passcode|payment|credit.?card|cvv|secret|token|密码|支付|验证码", re.IGNORECASE
)
Risk = Literal["low", "medium", "high"]


class BrowserRefused(Exception):
    """The plan may not run, or the driver failed; the message says why.

    `code`: "invalid" (the plan breaks a rule), "approval" (missing or wrong approval) or
    "driver" (the driver could not run it or answered badly).
    """

    def __init__(
        self, message: str, code: Literal["invalid", "approval", "driver"] = "invalid"
    ) -> None:
        super().__init__(message)
        self.code = code


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Locator(_Frozen):
    kind: Literal["role", "label", "test_id"]
    value: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, min_length=1, max_length=200)


class Inspect(_Frozen):
    type: Literal["inspect"] = "inspect"


class Navigate(_Frozen):
    type: Literal["navigate"] = "navigate"
    url: str = Field(min_length=1, max_length=2_048)


class Click(_Frozen):
    type: Literal["click", "download"] = "click"
    locator: Locator


class Enter(_Frozen):
    """`select` picks an option; `fill` types text."""

    type: Literal["select", "fill"]
    locator: Locator
    value: str = Field(max_length=2_000)


Action = Annotated[Inspect | Navigate | Click | Enter, Field(discriminator="type")]


class BrowserPlan(_Frozen):
    start_url: str = Field(min_length=1, max_length=2_048)
    actions: tuple[Action, ...] = Field(min_length=1, max_length=MAX_ACTIONS)


class EvaluatedPlan(_Frozen):
    start_origin: str
    # Fill values are shown as "[redacted]"; the hash still covers them.
    actions: tuple[dict[str, object], ...]
    requires_approval: bool
    risk: Risk
    plan_hash: str


class PageView(_Frozen):
    """What the driver reports after running a plan."""

    final_url: str = Field(max_length=2_048)
    verified: Literal[True]
    title: str = Field(default="", max_length=1_000)
    text: str = Field(default="", max_length=200_000)


def origin_of(url: str) -> str:
    """The origin of a credential-free http(s) address; BrowserRefused otherwise."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise BrowserRefused("Browser address must be valid HTTP(S)") from error
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise BrowserRefused("Browser address must be valid HTTP(S)")
    if parts.username or parts.password:
        raise BrowserRefused("Browser address must not carry a user name or password")
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    default = {"http": 80, "https": 443}[parts.scheme]
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def _check_locator(locator: Locator, filling: bool) -> None:
    if not locator.value.strip() or (locator.name is not None and not locator.name.strip()):
        raise BrowserRefused("Browser locator must not be blank")
    if locator.kind == "role" and locator.value not in ROLES:
        raise BrowserRefused(f"Role must be one of: {', '.join(sorted(ROLES))}")
    if filling and _SENSITIVE.search(f"{locator.value} {locator.name or ''}"):
        raise BrowserRefused("Plan fills a password, payment or code field; do that yourself")


class BrowserPolicy:
    def __init__(self, allowed_origins: tuple[str, ...]) -> None:
        self.allowed = frozenset(origin_of(origin) for origin in allowed_origins)
        if not self.allowed:
            raise BrowserRefused("At least one browser origin must be allowed")
        self._challenges: dict[str, tuple[str, float]] = {}

    def allowed_url(self, url: str) -> str:
        origin = origin_of(url)
        if origin not in self.allowed:
            raise BrowserRefused(f"Origin is not allowed: {origin}")
        return origin

    def evaluate(self, plan: BrowserPlan) -> EvaluatedPlan:
        start = self.allowed_url(plan.start_url)
        risk: Risk = "low"
        shown: list[dict[str, object]] = []
        for action in plan.actions:
            if isinstance(action, Navigate):
                self.allowed_url(action.url)
            if isinstance(action, Click | Enter):
                _check_locator(action.locator, action.type == "fill")
            if action.type == "fill":
                risk = "high"
            elif action.type != "inspect" and risk == "low":
                risk = "medium"
            dumped = action.model_dump(exclude_none=True)
            shown.append({**dumped, "value": "[redacted]"} if action.type == "fill" else dumped)
        canonical = {"plan": plan.model_dump(mode="json"), "allowed": sorted(self.allowed)}
        digest = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
        return EvaluatedPlan(
            start_origin=start,
            actions=tuple(shown),
            risk=risk,
            requires_approval=risk != "low",
            plan_hash=digest,
        )

    def challenge(self, plan: BrowserPlan) -> tuple[str, str]:
        """(plan hash, nonce): the nonce approves this exact plan once, within ten minutes."""
        plan_hash = self.evaluate(plan).plan_hash
        nonce = secrets.token_urlsafe(24)
        self._challenges[plan_hash] = (_sha(nonce), time.monotonic() + CHALLENGE_TTL_S)
        return plan_hash, nonce

    def authorize(self, plan: BrowserPlan, plan_hash: str, nonce: str) -> EvaluatedPlan:
        evaluated = self.evaluate(plan)
        if not evaluated.requires_approval:
            return evaluated
        expected, deadline = self._challenges.pop(evaluated.plan_hash, ("", 0.0))
        fresh = time.monotonic() < deadline
        if (
            plan_hash != evaluated.plan_hash
            or not fresh
            or not hmac.compare_digest(expected, _sha(nonce))
        ):
            raise BrowserRefused(
                "Approval does not match this plan, or was used or expired", "approval"
            )
        return evaluated


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
