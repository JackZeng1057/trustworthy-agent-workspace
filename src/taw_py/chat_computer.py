"""`/computer`: the controlled browser's state, and the plans it ran (agent.md 5.16).

Ported from TAW's `/computer`, which shows the driver's state. Plans that click
or type are approved through the API, not from here; this only reads.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from taw_py.adapters.browser_driver import Browser
    from taw_py.chat import ChatSession

RUNS_SHOWN = 10
_HOW = ("在 ~/.taw-py/provider.env 或环境变量里设 TAW_BROWSER_ALLOWED_ORIGINS"
        "（允许的网站，逗号分隔）和 TAW_BROWSER_DRIVER_URL"
        "（本机驱动地址，如 http://127.0.0.1:9333/run）。")  # fmt: skip
_STATUS = {"running": "进行中", "succeeded": "完成", "failed": "失败"}


def browser_state(browser: Browser) -> str:
    return "驱动就绪" if browser.ready else f"未启用（{browser.reason}）"


def computer(session: ChatSession, _arg: str) -> None:
    runtime = session.runtime
    browser = runtime.browser
    origins = "、".join(sorted(browser.policy.allowed)) if browser.policy else "未设置"
    driver = browser.driver.endpoint if browser.driver else "未设置"
    session.say("受控浏览器：", "dim")
    session.say(f"  状态       {browser_state(browser)}")
    session.say(f"  允许网站   {origins}")
    session.say(f"  驱动地址   {driver}")
    offered = "会交给模型（只能看，不能点或填）" if browser.ready else "不提供"
    session.say(f"  看网页工具 {offered}")
    session.say("  点击/填写  要人审批：走 API 的 /browser/plans/challenge 再 execute")
    if not browser.ready:
        session.say(_HOW, "dim")
    runs = runtime.browser_ledger.listing(RUNS_SHOWN) if runtime.browser_ledger else []
    if runs:
        session.say(f"最近 {len(runs)} 次执行：", "dim")
    for run in runs:
        when = time.strftime("%m-%d %H:%M", time.localtime(run["created"]))
        outcome = run["final_url"] or run["error"][:60]
        session.say(f"  {when}  {_STATUS.get(run['status'], run['status'])}  "
                    f"{run['start_origin']} · {len(run['actions'])} 步 · {outcome}")  # fmt: skip
