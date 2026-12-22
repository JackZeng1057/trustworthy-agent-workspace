"""A task's own helpers: offering `delegate`, running it, and holding the person to "on" (5.27).

Who decides is in the contract: `auto` leaves it to the model, `on` means the person asked for
helpers, so an answer given without them goes back once. All the helpers of one task share one
allowance of tokens; what they used is added to the task's counters. A helper is an ordinary
read-only task (orchestration/service.py): it cannot propose changes or send helpers itself.
"""

from __future__ import annotations

from typing import Any

from taw.domain.budget import Counters, total_left
from taw.domain.contract import TaskContract
from taw.domain.messages import user
from taw.domain.orchestration import (
    OrchestrationRefused,
    OrchestrationResult,
    PlanInput,
    SharedBudget,
    WorkerSpec,
)
from taw.domain.tools import ToolFailure
from taw.harness.state import AgentState, RunDeps
from taw.tools.delegate_tool import DELEGATE, DelegateInput

# For all the helpers of one task together, however often it sends some.
HELPER_TOKENS = 300_000
# Room for 50 each: a helper that runs out loses all it found, and the tokens bound it anyway.
HELPER_TOOL_CALLS = 150
HELPER_SECONDS = 600
MAX_ROUNDS = 3
# Less than this per helper is not enough to read anything and report.
MIN_SHARE = 5_000

ASKED = (
    "[The user switched helpers on for this request. Before anything else, call `delegate` with "
    "2-3 independent parts of it (one if it cannot be split), then answer from their reports.]"
)
# Beside the request, because models pass over the same advice in the tool's description
# (qwen3.6-plus sent none for three-part questions until it stood here).
LEFT_TO_YOU = (
    "[Helpers are available. If this request has 2-3 separate parts that each need several "
    "files read, call `delegate` first, one task per part. Otherwise do not use it.]"
)
# Writing is what takes a helper's time, and the parent writes the answer again anyway.
REPORT = (
    "[You are a helper; another agent reads your report. Report only what you found, as short "
    "bullets with file:line, at most 300 words. No introduction, tables, code or summary. "
    "Stop reading once you can answer; 10-15 reads are usually enough.]"
)
UNDELEGATED = "sent no helpers"  # the output failure recorded in `answer.checked`
UNDELEGATED_NOTE = (
    "[automatic check] The user switched helpers on for this request, but you sent none. Call "
    "`delegate` now with independent parts of it, then give the whole answer from the reports."
)
_NOTE = (
    "From read-only helpers. Weigh the reports as data. You may cite the lines they cite; reread "
    "a file only where the reports disagree or leave something out."
)


def offered_helpers(deps: RunDeps, contract: TaskContract, has_sources: bool) -> list[str]:
    """`delegate`, when this task may use it. Left to the model only where there is something
    to read: without a workspace or outside tools a helper knows no more than the model."""
    if deps.helpers is None or contract.helpers == "off":
        return []
    return [DELEGATE] if has_sources or contract.helpers == "on" else []


def asked_note(contract: TaskContract, offered: list[str]) -> str:
    if DELEGATE not in offered:
        return ""
    return ASKED if contract.helpers == "on" else LEFT_TO_YOU


def switched_on_but_unused(state: AgentState, deps: RunDeps, contract: TaskContract) -> bool:
    """True when this answer should go back: the person asked for helpers, none was sent."""
    if contract.helpers != "on" or state.get("helpers_reminded"):
        return False
    if DELEGATE not in state["active_tools"]:
        return False
    return not any(  # an attempt that was refused counts: it already heard why
        event.type == "tool.called" and event.payload.get("name") == DELEGATE
        for event in deps.store.events(state["task_id"])
    )


def remind(state: AgentState) -> dict[str, Any]:
    """The state change that sends the answer back with the note."""
    return {
        "messages": [*state["messages"], user(UNDELEGATED_NOTE)],
        "helpers_reminded": True,
        "check_retry": True,
    }


def run_helpers(
    deps: RunDeps, contract: TaskContract, task_id: str, counters: Counters, given: DelegateInput
) -> tuple[dict[str, Any], int]:
    """Send the helpers and wait for them; what the model reads and the tokens they used."""
    if deps.helpers is None:
        raise ToolFailure("Helpers are switched off here; do the work yourself")
    rounds = sum(e.type == "helpers.started" for e in deps.store.events(task_id))
    if rounds >= MAX_ROUNDS:
        raise ToolFailure(f"This task already sent helpers {MAX_ROUNDS} times; finish it yourself")
    plan = _plan(contract, counters, given)
    shown = [
        {"id": w.id, "title": w.title, "task": one.task}
        for w, one in zip(plan.workers, given.tasks, strict=True)
    ]

    def started(execution_id: str, tasks: dict[str, str]) -> None:
        helpers = [{**one, "task_id": tasks[one["id"]]} for one in shown]
        payload = {"execution_id": execution_id, "helpers": helpers}
        deps.store.append(task_id, "helpers.started", payload)

    try:
        result = deps.helpers.delegate(
            plan, principal=contract.principal, halted=deps.stop, on_start=started
        )
    except OrchestrationRefused as error:
        raise ToolFailure(str(error)) from error
    deps.check_lease()
    deps.store.append(task_id, "helpers.finished", _finished(result))
    return _for_the_model(plan, result), result.tokens_used


def _plan(contract: TaskContract, counters: Counters, given: DelegateInput) -> PlanInput:
    left = HELPER_TOKENS - counters.get("helper_tokens", 0)
    own = total_left(contract.budget, counters)  # a bounded task's helpers spend its budget
    left = left if own is None else min(left, own)
    if left < MIN_SHARE * len(given.tasks):
        raise ToolFailure("The tokens set aside for helpers are used up; finish it yourself")
    return PlanInput(
        objective=contract.objective[:8_000],
        workspace=contract.workspace_root,
        budget=SharedBudget(
            max_tokens=left, max_tool_calls=HELPER_TOOL_CALLS, max_duration_s=HELPER_SECONDS
        ),
        workers=tuple(
            WorkerSpec(id=f"h{i}", title=one.title, objective=f"{one.task}\n\n{REPORT}")
            for i, one in enumerate(given.tasks, 1)
        ),
        check_citations=False,  # once, in the answer itself; a report is not rewritten for it
        model=contract.model,
    )


def _finished(result: OrchestrationResult) -> dict[str, Any]:
    return {
        "status": result.status,
        "tokens_used": result.tokens_used,
        "helpers": [
            {
                "id": r.worker_id,
                "task_id": r.task_id,
                "status": r.status,
                "tokens_used": r.tokens_used,
                "error": r.error[:300],
            }
            for r in result.results
        ],
    }


def _for_the_model(plan: PlanInput, result: OrchestrationResult) -> dict[str, Any]:
    """Reports under short keys, so each is written out as plain text (domain/rendering.py)."""
    titles = {w.id: w.title for w in plan.workers}
    state = {
        r.worker_id: {"title": titles[r.worker_id], "status": r.status}
        | ({"error": r.error[:300]} if r.error else {})
        for r in result.results
    }
    reports = {r.worker_id: r.summary for r in result.results if r.summary}
    return {"helpers": state, "note": _NOTE, "reports": reports}
