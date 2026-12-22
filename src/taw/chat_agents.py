"""`/agents`: who may send helpers, recent runs, and running a plan by hand (5.17, 5.27).

`/agents auto|on|off` sets it for the next questions: the model decides, always, never.

Ported from TAW's `agents status|plan`. `/agents TASK | TASK` splits the work
over up to three workers in the current workspace with a default shared
budget, waits, and shows each worker's answer in plan order. Ctrl+C cancels:
workers stop before their next model call.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from taw.domain.contract import HelpersMode
from taw.domain.orchestration import (
    OrchestrationRefused,
    OrchestrationResult,
    PlanInput,
    SharedBudget,
    WorkerSpec,
)
from taw.env import env
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session

MODES: dict[str, tuple[HelpersMode, str, str]] = {
    "auto": ("auto", "the model decides when a question is worth splitting", "由模型决定要不要派"),
    "on": ("on", "every question sends helpers", "每个问题都派"),
    "off": ("off", "no question sends helpers", "都不派"),
}
DEFAULT_BUDGET = SharedBudget(max_tokens=300_000, max_tool_calls=60, max_duration_s=600)
RUNS_SHOWN = 5
_STATUS = {
    "running": ("running", "进行中"),
    "completed": ("all done", "全部完成"),
    "partial": ("partly done", "部分完成"),
    "failed": ("failed", "失败"),
    "cancelled": ("cancelled", "已取消"),
}


def default_helpers() -> HelpersMode:
    """`TAW_HELPERS=on|off`; otherwise the model decides (design.md 5.27)."""
    return MODES.get(env("HELPERS", "").strip().lower(), MODES["auto"])[0]


def _state(status: str) -> str:
    return t(*_STATUS[status]) if status in _STATUS else status


def _usage() -> str:
    return t(
        "Usage: /agents auto|on|off sets who may send helpers"
        " · /agents task one | task two [| task three]"
        " shares them among helpers working at once",
        "用法：/agents auto|on|off 定派不派助手"
        " · /agents 子任务一 | 子任务二 [| 子任务三] 分给几个助手同时做",
    )


def agents(session: Session, arg: str) -> None:
    service = session.runtime.orchestration
    if service is None:
        session.say(t("Multi-agent is not set up.", "多 Agent 没有装配。"), "red")
        return
    if arg.strip().lower() in MODES:
        _choose(session, arg.strip().lower(), service.coordinator.enabled)
        return
    parts = [part.strip() for part in arg.split("|") if part.strip()]
    if not parts:
        _status(session, service.coordinator.enabled, service.ledger.listing(RUNS_SHOWN))
        return
    workers = tuple(WorkerSpec(id=f"w{i}", objective=text) for i, text in enumerate(parts, 1))
    given = PlanInput(
        objective=" | ".join(parts),
        workspace=session.workspace,
        budget=DEFAULT_BUDGET,
        workers=workers,
        check_citations=session.check_citations,  # as the conversation's own answers
    )
    try:
        result = _run(session, given)
    except OrchestrationRefused as error:
        session.say(t(f"Not started: {error}", f"没有开始：{error}"), "red")
        return
    if result is not None:
        _show(session, result)


def _choose(session: Session, name: str, enabled: bool) -> None:
    if not enabled:
        session.say(_off(), "red")
        return
    session.helpers, english, chinese = MODES[name]
    session.say(t(f"Helpers: {name}, {english}.", f"助手：{name}，{chinese}。"), "dim")


def _off() -> str:
    return t(
        "Helpers are switched off here (TAW_MULTI_AGENT_ENABLED=false).",
        "这里关掉了助手（TAW_MULTI_AGENT_ENABLED=false）。",
    )


def _run(session: Session, given: PlanInput) -> OrchestrationResult | None:
    service = session.runtime.orchestration
    assert service is not None
    service.coordinator.plan(given)  # refuse before printing anything
    if session.runtime.enterprise:  # each worker is then checked as a task (design.md 5.22.1)
        session.runtime.enterprise.require(
            session.runtime.actor, "task:create", "orchestration:new"
        )
    cancel, outcome = threading.Event(), {}
    failure: list[Exception] = []
    n, tokens, secs = len(given.workers), DEFAULT_BUDGET.max_tokens, DEFAULT_BUDGET.max_duration_s
    session.say(
        t(
            f"Sharing among {n} helpers at once (read-only, shared budget {tokens:,} tokens,"
            f" {secs} s); Ctrl+C cancels…",
            f"分给 {n} 个助手同时做（只读，共用预算 {tokens:,} Token、{secs} 秒）；Ctrl+C 取消……",
        ),
        "dim",
    )

    def work() -> None:
        try:
            outcome["result"] = service.run(given, cancel, session.runtime.principal)[1]
        except Exception as error:  # shown below; the ledger already has it
            failure.append(error)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    while thread.is_alive():
        try:
            thread.join(0.2)
        except KeyboardInterrupt:
            cancel.set()
            session.say(
                t("Cancelling; waiting for the helpers to stop…", "正在取消，等助手停下……"), "dim"
            )
    if failure:
        session.say(t(f"Not finished: {failure[0]}", f"没做完：{failure[0]}"), "red")
        return None
    return outcome.get("result")


def _show(session: Session, result: OrchestrationResult) -> None:
    state, used = _state(result.status), result.tokens_used
    session.say(
        t(f"Result: {state} · {used:,} tokens in all", f"结果：{state} · 共用 {used:,} Token"),
        "dim",
    )
    for item in result.results:
        mark = "✓" if item.status == "completed" else "✗"
        spent = f"{item.tokens_used:,}"
        session.say(
            t(
                f"\n{mark} {item.worker_id} ({spent} tokens)",
                f"\n{mark} {item.worker_id}（{spent} Token）",
            )
        )
        session.say(item.summary or "", None)
        if item.error:
            session.say(f"  {item.error}", "red")


def _status(session: Session, enabled: bool, runs: list[dict[str, Any]]) -> None:
    if enabled:
        mode, english, chinese = MODES[session.helpers]
        session.say(t(f"Helpers: {mode}, {english}", f"助手：{mode}，{chinese}"), "dim")
    else:
        session.say(_off(), "dim")
    session.say(
        t(
            "  At most 3 helpers, one level only; helpers can only read: no file changes,"
            " approvals or further helpers; the budget is split evenly",
            "  最多 3 个助手、只派一层；助手只能读，不能改文件、批准或再派助手；预算平分",
        )
    )
    session.say(f"  {_usage()}", "dim")
    for run in runs:
        when = time.strftime("%m-%d %H:%M", time.localtime(run["created"]))
        workers = len(run["plan"]["workers"])
        used = (run["result"] or {}).get("tokens_used", 0)
        state, goal = _state(run["status"]), run["plan"]["objective"][:40]
        session.say(
            t(
                f"  {when}  {state}  {workers} helpers · {used:,} tokens · {goal}",
                f"  {when}  {state}  {workers} 个助手 · {used:,} Token · {goal}",
            )
        )
