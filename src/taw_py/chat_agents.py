"""`/agents`: multi-agent state, recent runs, and running one from the terminal (5.17).

Ported from TAW's `agents status|plan`. `/agents 子任务 | 子任务` splits the work
over up to three workers in the current workspace with a default shared
budget, waits, and shows each worker's answer in plan order. Ctrl+C cancels:
workers stop before their next model call.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from taw_py.domain.orchestration import (
    OrchestrationRefused,
    OrchestrationResult,
    PlanInput,
    SharedBudget,
    WorkerSpec,
)

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

DEFAULT_BUDGET = SharedBudget(max_tokens=300_000, max_tool_calls=60, max_duration_s=600)
RUNS_SHOWN = 5
_STATUS = {"running": "进行中", "completed": "全部完成", "partial": "部分完成", "failed": "失败",
           "cancelled": "已取消"}  # fmt: skip
_USAGE = "用法：/agents 看状态 · /agents 子任务一 | 子任务二 [| 子任务三] 分给几个助手同时做"


def agents(session: ChatSession, arg: str) -> None:
    service = session.runtime.orchestration
    if service is None:
        session.say("多 Agent 没有装配。", "red")
        return
    parts = [part.strip() for part in arg.split("|") if part.strip()]
    if not parts:
        _status(session, service.coordinator.enabled, service.ledger.listing(RUNS_SHOWN))
        return
    workers = tuple(WorkerSpec(id=f"w{i}", objective=text) for i, text in enumerate(parts, 1))
    given = PlanInput(objective=" | ".join(parts), workspace=session.workspace,
                      budget=DEFAULT_BUDGET, workers=workers)  # fmt: skip
    try:
        result = _run(session, given)
    except OrchestrationRefused as error:
        session.say(f"没有开始：{error}", "red")
        return
    if result is not None:
        _show(session, result)


def _run(session: ChatSession, given: PlanInput) -> OrchestrationResult | None:
    service = session.runtime.orchestration
    assert service is not None
    service.coordinator.plan(given)  # refuse before printing anything
    if session.runtime.enterprise:  # each worker is then checked as a task (agent.md 5.22.1)
        session.runtime.enterprise.require(session.runtime.actor, "task:create",
                                           "orchestration:new")  # fmt: skip
    cancel, outcome = threading.Event(), {}
    failure: list[Exception] = []
    session.say(f"分给 {len(given.workers)} 个助手同时做（只读，共用预算 "
                f"{DEFAULT_BUDGET.max_tokens:,} Token、{DEFAULT_BUDGET.max_duration_s} 秒）；"
                "Ctrl+C 取消……", "dim")  # fmt: skip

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
            session.say("正在取消，等助手停下……", "dim")
    if failure:
        session.say(f"没做完：{failure[0]}", "red")
        return None
    return outcome.get("result")


def _show(session: ChatSession, result: OrchestrationResult) -> None:
    session.say(f"结果：{_STATUS.get(result.status, result.status)} · 共用 "
                f"{result.tokens_used:,} Token", "dim")  # fmt: skip
    for item in result.results:
        mark = "✓" if item.status == "completed" else "✗"
        session.say(f"\n{mark} {item.worker_id}（{item.tokens_used:,} Token）")
        session.say(item.summary or "", None)
        if item.error:
            session.say(f"  {item.error}", "red")


def _status(session: ChatSession, enabled: bool, runs: list[dict[str, Any]]) -> None:
    state = "开启" if enabled else "关闭（设 TAW_MULTI_AGENT_ENABLED=true 开启）"
    session.say(f"多 Agent：{state}", "dim")
    session.say("  最多 3 个助手、只派一层；助手只能读，不能改文件、批准或再派助手；预算平分")
    session.say(f"  {_USAGE}", "dim")
    for run in runs:
        when = time.strftime("%m-%d %H:%M", time.localtime(run["created"]))
        workers = len(run["plan"]["workers"])
        used = (run["result"] or {}).get("tokens_used", 0)
        session.say(f"  {when}  {_STATUS.get(run['status'], run['status'])}  {workers} 个助手 · "
                    f"{used:,} Token · {run['plan']['objective'][:40]}")  # fmt: skip
