"""Every ledger in `taw.sqlite`, read-only, as audit items (design.md 5.22.2).

Only the fields listed here leave the database: ids, hashes, names, statuses,
who decided and when. Questions, file contents, tool arguments and results,
notes and page text never do. Things still in progress (undecided proposals,
running browser plans and multi-agent runs) wait for a later export.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from taw.domain.audit import AuditItem

Detail = Callable[[dict[str, Any]], dict[str, Any]]
ERROR_CHARS = 300


def _pick(*names: str) -> Detail:
    return lambda payload: {name: payload[name] for name in names if name in payload}


def _started(payload: dict[str, Any]) -> dict[str, Any]:
    contract = payload.get("contract")
    if not isinstance(contract, dict):
        return {"resumed": bool(payload.get("resumed"))}
    objective = str(contract.get("objective", ""))
    kept = _pick(
        "principal",
        "workspace_root",
        "autonomy",
        "model",
        "memory",
        "skills",
        "mode",
        "content_hash",
    )(contract)
    return {
        **kept,
        "objective_sha256": hashlib.sha256(objective.encode()).hexdigest(),
        "objective_chars": len(objective),
    }


def _ended(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": payload.get("status"),
        "counters": payload.get("counters", {}),
        "error": str(payload.get("error", ""))[:ERROR_CHARS],
    }


TASK_EVENTS: dict[str, Detail] = {
    "run.started": _started,
    "model.routed": _pick("selected", "category"),
    "model.completed": _pick("call", "provider", "finish_reason", "tool_calls", "usage"),
    "model.failed": _pick("call", "model", "provider", "error"),
    "tool.called": _pick("name"),
    "tool.completed": lambda p: {
        "name": p.get("name"),
        "failed": bool(p.get("failed")),
        **_pick("byte_size", "truncated")(p),
    },
    "action.proposed": _pick("action_id", "path", "operation", "status"),
    "approval.requested": _pick("action_ids"),
    "action.resolved": _pick("action_id", "path", "operation", "status", "decided_by"),
    "memory.recalled": _pick("memory_ids"),
    "memory.proposed": _pick("proposal_id", "kind", "status"),
    "skill.proposed": _pick("proposal_id", "name", "status"),
    "enterprise.denied": _pick("principal", "permission", "resource", "code"),
    "run.completed": _ended,
    "run.failed": _ended,
    "budget.exceeded": _ended,
}


def read_audit(database: Path, since: float = 0.0) -> list[AuditItem]:
    """Everything recorded at or after `since` (seconds), from every ledger that exists."""
    if not database.exists():
        return []
    items: list[AuditItem] = []
    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as conn:
        for source in (_tasks, _actions, _memory, _skills, _browser, _orchestration, _decisions):
            try:
                items.extend(source(conn, since))
            except sqlite3.OperationalError as error:  # that ledger was never created here
                if "no such table" not in str(error):
                    raise
    return items


def _tasks(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    kinds = ", ".join("?" * len(TASK_EVENTS))
    owners = dict(_owners(conn, since))
    rows = conn.execute(
        f"SELECT task_id, sequence, type, payload, at FROM events "  # noqa: S608
        f"WHERE at >= ? AND type IN ({kinds})",
        (since, *TASK_EVENTS),
    )
    for task_id, sequence, kind, payload, at in rows:
        detail = TASK_EVENTS[kind](json.loads(payload))
        actor = detail.get("decided_by") if kind == "action.resolved" else owners.get(task_id)
        yield AuditItem(at, "task", f"{task_id}#{sequence}", kind, task_id, actor, detail)


def _owners(conn: sqlite3.Connection, since: float) -> Iterator[tuple[str, str]]:
    """Task id -> who created it, for the tasks with events in range."""
    query = (
        "SELECT task_id, payload FROM events WHERE type = 'run.started' AND "
        "task_id IN (SELECT task_id FROM events WHERE at >= ?)"
    )
    rows = conn.execute(query, (since,))
    for task_id, payload in rows:
        principal = (json.loads(payload).get("contract") or {}).get("principal")
        if principal:
            yield task_id, principal


def _actions(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    rows = conn.execute(
        "SELECT action_id, sequence, type, at, payload FROM action_audit WHERE at >= ?", (since,)
    )
    for action_id, sequence, kind, at, payload in rows:
        found = json.loads(payload)
        detail = _pick("path", "operation", "proposal_hash", "status")(found)
        yield AuditItem(
            at, "action", f"{action_id}#{sequence}", kind, action_id, found.get("actor"), detail
        )


def _decided(conn: sqlite3.Connection, table: str, since: float) -> Iterator[dict[str, Any]]:
    rows = conn.execute(f"SELECT record FROM {table} WHERE status != 'proposed'")  # noqa: S608
    for (record,) in rows:
        found = json.loads(record)
        if (found.get("decided") or 0) >= since:
            yield found


def _memory(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    for p in _decided(conn, "memory_proposals", since):
        draft = p.get("draft", {})
        detail = {
            "kind": draft.get("kind"),
            "scope": draft.get("scope"),
            "classification": draft.get("classification"),
            **_pick("proposal_hash", "status", "memory_id", "proposed_by")(p),
        }
        yield AuditItem(
            p["decided"],
            "memory",
            p["id"],
            f"memory.{p['status']}",
            p["id"],
            p.get("decided_by"),
            detail,
        )


def _skills(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    for p in _decided(conn, "skill_proposals", since):
        kept = _pick("proposal_hash", "status", "version", "replaces", "proposed_by")(p)
        detail = {"name": p.get("draft", {}).get("name"), **kept}
        yield AuditItem(
            p["decided"],
            "skill",
            p["id"],
            f"skill.{p['status']}",
            p["id"],
            p.get("decided_by"),
            detail,
        )


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}" if parts.hostname else ""


def _browser(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    rows = conn.execute(
        "SELECT id, plan_hash, start_origin, risk, actor, status, final_url, "
        "updated FROM browser_executions WHERE status != 'running' "
        "AND updated >= ?",
        (since,),
    )
    for run_id, plan_hash, origin, risk, actor, status, final_url, updated in rows:
        detail = {
            "plan_hash": plan_hash,
            "start_origin": origin,
            "risk": risk,
            "status": status,
            "final_origin": _origin(final_url),
        }
        yield AuditItem(updated, "browser", run_id, f"browser.{status}", run_id, actor, detail)


def _orchestration(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    rows = conn.execute(
        "SELECT id, plan_hash, status, plan, updated FROM "
        "orchestration_executions WHERE status != 'running' AND updated >= ?",
        (since,),
    )
    for run_id, plan_hash, status, plan, updated in rows:
        workers = len(json.loads(plan).get("workers", []))
        detail = {"plan_hash": plan_hash, "status": status, "workers": workers}
        yield AuditItem(
            updated, "orchestration", run_id, f"orchestration.{status}", run_id, None, detail
        )


def _decisions(conn: sqlite3.Connection, since: float) -> Iterator[AuditItem]:
    rows = conn.execute(
        "SELECT rowid, at, principal, permission, resource, allowed, code, "
        "reason FROM enterprise_decisions WHERE at >= ?",
        (since,),
    )
    for rowid, at, principal, permission, resource, allowed, code, reason in rows:
        detail = {
            "permission": permission,
            "resource": resource,
            "allowed": bool(allowed),
            "code": code,
            "reason": reason,
        }
        yield AuditItem(at, "decision", str(rowid), "decision", resource, principal, detail)
