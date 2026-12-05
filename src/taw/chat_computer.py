"""`/computer`: the controlled browser's state, and the plans it ran (design.md 5.16).

Ported from TAW's `/computer`, which shows the driver's state. Plans that click
or type are approved through the API, not from here; this only reads.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from taw.chat_view import pad
from taw.i18n import lang, t

if TYPE_CHECKING:
    from taw.adapters.browser_driver import Browser
    from taw.chat_session import Session

RUNS_SHOWN = 10
_STATUS = {
    "running": ("running", "进行中"),
    "succeeded": ("done", "完成"),
    "failed": ("failed", "失败"),
}


def _how() -> str:
    return t(
        "Set TAW_BROWSER_ALLOWED_ORIGINS (the allowed sites, comma-separated) and"
        " TAW_BROWSER_DRIVER_URL (the local driver, e.g. http://127.0.0.1:9333/run)"
        " in ~/.taw/provider.env or the environment.",
        "在 ~/.taw/provider.env 或环境变量里设 TAW_BROWSER_ALLOWED_ORIGINS"
        "（允许的网站，逗号分隔）和 TAW_BROWSER_DRIVER_URL"
        "（本机驱动地址，如 http://127.0.0.1:9333/run）。",
    )


def browser_state(browser: Browser) -> str:
    if browser.ready:
        return t("driver ready", "驱动就绪")
    return t(f"off ({browser.reason})", f"未启用（{browser.reason}）")


def computer(session: Session, _arg: str) -> None:
    runtime = session.runtime
    browser = runtime.browser
    unset = t("not set", "未设置")
    origins = t(", ", "、").join(sorted(browser.policy.allowed)) if browser.policy else unset
    driver = browser.driver.endpoint if browser.driver else unset
    offered = (
        t(
            "given to the model (look only: no clicking or typing)",
            "会交给模型（只能看，不能点或填）",
        )
        if browser.ready
        else t("not offered", "不提供")
    )
    session.say(t("Controlled browser:", "受控浏览器："), "dim")
    rows = (
        (("Status", "状态"), browser_state(browser)),
        (("Allowed sites", "允许网站"), origins),
        (("Driver", "驱动地址"), driver),
        (("Page viewing", "看网页工具"), offered),
        (
            ("Click/type", "点击/填写"),
            t(
                "needs a person's approval: the API's /browser/plans/challenge, then execute",
                "要人审批：走 API 的 /browser/plans/challenge 再 execute",
            ),
        ),
    )
    for label, value in rows:
        session.say(f"  {pad(t(*label), 15 if lang() == 'en' else 11)}{value}")
    if not browser.ready:
        session.say(_how(), "dim")
    _runs(session)


def _runs(session: Session) -> None:
    ledger = session.runtime.browser_ledger
    runs = ledger.listing(RUNS_SHOWN) if ledger else []
    if runs:
        session.say(t(f"Latest {len(runs)} runs:", f"最近 {len(runs)} 次执行："), "dim")
    for run in runs:
        when = time.strftime("%m-%d %H:%M", time.localtime(run["created"]))
        outcome = run["final_url"] or run["error"][:60]
        status = t(*_STATUS[run["status"]]) if run["status"] in _STATUS else run["status"]
        steps = len(run["actions"])
        session.say(
            t(
                f"  {when}  {status}  {run['start_origin']} · {steps} steps · {outcome}",
                f"  {when}  {status}  {run['start_origin']} · {steps} 步 · {outcome}",
            )
        )
