"""What the runtime did about the model on its own, as a person reads it (design.md 9.63, 9.64).

Shown as a step in the terminal and on the page: the provider ran out of credit and another
saved one carries the task on, or the network dropped and the call is tried again.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from taw.i18n import t


def switched_text(payload: Mapping[str, Any]) -> str:
    """Which provider ran out of credit and which one carries the task on (design.md 9.64)."""
    before = payload.get("from_provider") or payload.get("from", "")
    after = payload.get("to_provider") or payload.get("to", "")
    model = payload.get("to", "")
    return t(
        f"{before} is out of credit; switched to {after} ({model}) to carry on."
        f" Further costs go to {after}; new tasks in the next 30 minutes use it first",
        f"{before} 余额不足，已换到 {after}（{model}）接着做，"
        f"之后的费用记在 {after}；30 分钟内的新任务也先用它",
    )


def _retrying(payload: Mapping[str, Any]) -> tuple[str, str]:
    wait, attempt = float(payload.get("wait_s", 0)), payload.get("attempt", "?")
    return "retrying", t(
        f"The network dropped; retrying in {wait:g} s (attempt {attempt})",
        f"网络断了，{wait:g} 秒后重试（第 {attempt} 次）",
    )


MODEL_NOTES: dict[str, Callable[[Mapping[str, Any]], tuple[str, str]]] = {
    "model.switched": lambda p: ("switched", switched_text(p)),
    "model.retrying": _retrying,
}
