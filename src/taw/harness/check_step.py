"""The `check` node: output checks and citation checks before a run finishes (design.md 5.11).

The model's final answer is checked exactly. A failed output check, or (when the
contract asks for it) a citation that is certainly wrong, sends the answer back
once with what failed; a second failed output check fails the task. Citation
results are recorded either way as `answer.checked`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from taw.adapters.workspace import TEXT_EXTENSIONS, Workspace
from taw.domain.checks import (
    HARD_PROBLEMS,
    CitationResult,
    Seen,
    check_citations,
    check_output,
    never_opened,
    parse_citations,
)
from taw.domain.contract import TaskContract
from taw.domain.messages import user
from taw.domain.tools import ToolFailure
from taw.harness.delegate_step import UNDELEGATED, remind, switched_on_but_unused
from taw.harness.escalation import escalate
from taw.harness.state import AgentState, RunDeps, contract_of
from taw.harness.unedited import UNEDITED, asked_but_unedited, keep_answer, send_back
from taw.tools.table_tool import AGGREGATE_TABLE

MAX_CORRECTIONS = 1
MAX_CUT_OFF_RETRIES = 2  # empty or cut off because the output limit ran out (design.md 9.40)
EMPTY = "is empty"
EMPTY_NOTE = (
    "[automatic check] Your reply was empty, so it was not accepted. If it was cut off by the "
    "output limit, think less and keep it shorter. Give the whole answer now."
)
CUT_OFF = "was cut off by the output limit"
CUT_OFF_NOTE = (
    "[automatic check] Your reply was cut off by the output limit, so it was not accepted. "
    "Think less and keep it shorter. Give the whole answer again now."
)


def check_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    contract = contract_of(state)
    answer = state["messages"][-1].get("content") or ""
    if not answer.strip():  # an empty reply is never a finished task (design.md 9.35)
        return _empty(state, deps)
    if _last_finish(deps, state["task_id"]) == "length":  # text, but not all of it
        return _cut_off(state, deps)
    if (skipped := _skipped(state, deps, contract)) is not None:
        return skipped
    kept = keep_answer(state, deps, contract)
    return {**kept, **_checked({**state, **kept}, deps, contract)}  # type: ignore[typeddict-item]


def _checked(state: AgentState, deps: RunDeps, contract: TaskContract) -> dict[str, Any]:
    answer = state["messages"][-1].get("content") or ""
    failures = check_output(answer, contract.output_checks) if contract.output_checks else []
    results = _citations(state, deps, contract, answer)
    hard = [r for r in results if r.problem in HARD_PROBLEMS]
    done = state.get("corrections", 0)
    retry = bool(failures or (hard and contract.check_citations)) and done < MAX_CORRECTIONS
    if contract.output_checks or results:
        deps.store.append(
            state["task_id"], "answer.checked", _payload(failures, results, retry, done)
        )
    if retry:
        note = user(_feedback(failures, hard if contract.check_citations else []))
        return {
            "messages": [*state["messages"], note],
            "corrections": done + 1,
            "check_retry": True,
            **escalate(state, deps, "failed check"),
        }
    if failures:
        return {
            "check_retry": False,
            "status": "failed",
            "error": "The answer failed its output checks: " + "; ".join(failures),
        }
    return {"check_retry": False}


def _skipped(state: AgentState, deps: RunDeps, contract: TaskContract) -> dict[str, Any] | None:
    """What the person asked for and the task never did, sent back once each; None if nothing."""
    if switched_on_but_unused(state, deps, contract):  # helpers switched on, none sent (5.27)
        missing, update = UNDELEGATED, remind(state)
    elif asked_but_unedited(state, deps, contract):  # a change asked for, only described (9.79)
        missing, update = UNEDITED, send_back(state, deps)
    else:
        return None
    deps.store.append(state["task_id"], "answer.checked", _payload([missing], [], True, 0))
    return update


def _empty(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    """Ask again for the answer; a reply that stays empty fails the task.

    A reasoning model can spend the whole output limit thinking and return no text
    (`finish_reason` "length"; seen with DeepSeek, design.md 9.38). Such a reply gets up to
    MAX_CUT_OFF_RETRIES more tries apart from the one correction (the model node has raised
    the limit already); an empty reply for any other reason uses the correction.
    """
    cut_off = _last_finish(deps, state["task_id"]) == "length"
    key = "cut_offs" if cut_off else "corrections"
    done = state.get("cut_offs", 0) if cut_off else state.get("corrections", 0)
    retry = done < (MAX_CUT_OFF_RETRIES if cut_off else MAX_CORRECTIONS)
    deps.store.append(state["task_id"], "answer.checked", _payload([EMPTY], [], retry, done))
    if retry:
        return {
            "messages": [*state["messages"], user(EMPTY_NOTE)],
            key: done + 1,
            "check_retry": True,
            **escalate(state, deps, "empty answer"),
        }
    return {"check_retry": False, "status": "failed", "error": "The model gave an empty answer."}


def _cut_off(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    """A reply with text that stopped at the output limit is unfinished, never a completed task.

    It gets the same MAX_CUT_OFF_RETRIES as an empty cut-off reply (the model node has raised
    the limit already); still cut off after them, the task fails. The run's result carries the
    partial text (as a budget stop does); it is not saved as the task's answer."""
    done = state.get("cut_offs", 0)
    retry = done < MAX_CUT_OFF_RETRIES
    deps.store.append(state["task_id"], "answer.checked", _payload([CUT_OFF], [], retry, done))
    if retry:
        return {
            "messages": [*state["messages"], user(CUT_OFF_NOTE)],
            "cut_offs": done + 1,
            "check_retry": True,
            **escalate(state, deps, "answer cut off"),
        }
    return {
        "check_retry": False,
        "status": "failed",
        "error": "The answer was cut off by the output limit.",
        "answer": state["messages"][-1].get("content") or "",
    }


def _last_finish(deps: RunDeps, task_id: str) -> str:
    finished = [e for e in deps.store.events(task_id) if e.type == "model.completed"]
    return str(finished[-1].payload.get("finish_reason", "")) if finished else ""


def route_after_check(state: AgentState) -> str:
    return "model" if state.get("check_retry") else "finish"


def _citations(
    state: AgentState, deps: RunDeps, contract: TaskContract, answer: str
) -> list[CitationResult]:
    if not contract.workspace_root:
        return []
    citations = parse_citations(answer, TEXT_EXTENSIONS)
    if not citations:
        return []
    workspace = Workspace(contract.workspace_root)

    def lines(path: str) -> list[str] | None:
        try:
            return workspace.lines(path)
        except (ToolFailure, OSError):
            return None

    full = _full_paths(workspace, [c.path for c in citations], lines)
    citations = [replace(c, path=full.get(c.path, c.path)) for c in citations]
    seen = seen_lines(deps, state["task_id"])
    earlier = "\n".join(f"{t.question}\n{t.answer}\n{t.notes}" for t in contract.history)
    return never_opened(check_citations(citations, lines, seen), seen, earlier)


def _full_paths(
    workspace: Workspace, paths: list[str], lines: Callable[[str], list[str] | None]
) -> dict[str, str]:
    """A cited path that is no file but ends exactly one ("money.py" for src/x/money.py):
    that file. A model writing the short name had the file in view; sending the answer
    back for it cost a retry and two rereads in the code benchmark (design.md 9.40)."""
    short = {p for p in paths if lines(p) is None}
    if not short:
        return {}
    files = [str(f["path"]) for f in workspace.list_files()]
    found = {p: [f for f in files if f.endswith("/" + p)] for p in short}
    return {p: hits[0] for p, hits in found.items() if len(hits) == 1}


def seen_lines(deps: RunDeps, task_id: str) -> Seen:
    """What the task's successful reads, searches, counts and applied changes showed it."""
    seen, calls = Seen(), {}
    for event in deps.store.events(task_id):
        payload = event.payload
        if event.type == "tool.called":
            calls[payload.get("tool_call_id")] = payload
        elif event.type == "tool.completed" and not payload.get("failed"):
            called = calls.get(payload.get("tool_call_id"), {})
            _record(
                seen, str(payload.get("name")), called.get("input") or {}, payload.get("result")
            )
        elif event.type == "action.resolved" and payload.get("shown"):  # the applied lines
            start, end = payload["shown"]
            seen.add(str(payload["path"]), int(start), int(end))
        elif event.type == "helpers.finished":  # lines its helpers read back it too (5.27)
            for helper in filter(None, (h.get("task_id") for h in payload["helpers"])):
                for path, spans in seen_lines(deps, helper).ranges.items():
                    seen.ranges.setdefault(path, []).extend(spans)
    return seen


def _record(seen: Seen, name: str, args: dict[str, Any], result: Any) -> None:
    if name == "read_workspace_file" and args.get("path"):
        seen.add(str(args["path"]), int(args.get("start_line") or 1), args.get("end_line"))
    elif not isinstance(result, dict):
        return
    elif name == "search_workspace":
        columns = result.get("columns") or []
        for hit in result.get("hits", []):
            row = dict(zip(columns, hit, strict=False)) if isinstance(hit, list) else hit
            seen.add(str(row["path"]), *_hit_lines(row))
    elif name == "count_lines" and isinstance(result.get("files"), list):  # a directory search
        for hit in result["files"]:
            for number in hit.get("line_numbers", []):
                seen.add(str(hit["path"]), int(number), int(number))
    elif name in ("count_lines", AGGREGATE_TABLE) and result.get("path"):
        numbers = [*result.get("first_line_numbers", []), result.get("last_line_number")]
        for number in filter(None, numbers):
            seen.add(str(result["path"]), int(number), int(number))


def _hit_lines(hit: dict[str, Any]) -> tuple[int, int]:
    """A search hit shows one line (design.md 9.40); results saved before then, its chunk."""
    line = hit.get("line")
    return (
        (int(line), int(line))
        if line is not None
        else (int(hit["start_line"]), int(hit["end_line"]))
    )


def _payload(
    failures: list[str], results: list[CitationResult], retry: bool, done: int
) -> dict[str, Any]:
    return {
        "attempt": done + 1,
        "output_failures": failures,
        "citations": [
            {"label": r.citation.label, "problem": r.problem, "detail": r.detail} for r in results
        ],
        "retry": retry,
    }


def _feedback(failures: list[str], hard: list[CitationResult]) -> str:
    lines = ["[automatic check] Your answer was not accepted:"]
    lines += [f"- the answer {failure}" for failure in failures]
    lines += [f"- citation {r.citation.label}: {r.detail}" for r in hard]
    lines.append(
        "Read what you need, then give the whole answer again. Cite only lines you have "
        "read, as path:start-end."
    )
    return "\n".join(lines)
