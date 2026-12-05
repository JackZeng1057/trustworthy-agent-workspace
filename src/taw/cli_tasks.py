"""Shell subcommands for tasks and what they left behind (design.md 5.19).

Ported from TAW's `agent task|artifact|media|shell|browser evaluate` commands.
`taw task list|show`, `taw artifact show`, `taw capsule pack|verify|rerun`,
`taw media inspect`, `taw shell run` and `taw browser check`. Task and artifact
ids may be shortened to any unique prefix, as `/rerun` and `taw action` allow.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from taw.adapters.config import setting
from taw.adapters.sandbox import choose_sandbox
from taw.adapters.sqlite_store import SqliteStore
from taw.capsules.service import file_hasher, load, pack
from taw.chat_capsule import capsule, rerun
from taw.cli_info import Handler, shell_session, split_workspace
from taw.domain.attachments import AttachmentRefused, inspect
from taw.domain.browser import BrowserPlan, BrowserRefused
from taw.domain.capsule import CapsuleRefused, changed_files
from taw.domain.execution import Command, ExecutionDenied
from taw.i18n import t

LISTED = 20
_TASK_USAGE = (
    "usage: taw task list [COUNT] | show ID | run QUESTION… | resume ID",
    "usage: taw task list [数量] | show 编号 | run 问题… | resume 编号",
)


def task_id(store: SqliteStore, prefix: str) -> str:
    found = [t for t in store.tasks(limit=5_000) if t.startswith(prefix)]
    if len(found) != 1:
        raise SystemExit(
            t(
                f"No single task starts with {prefix!r} ({len(found)} found)",
                f"没有唯一以 {prefix!r} 开头的任务（找到 {len(found)} 个）",
            )
        )
    return found[0]


def _task(argv: list[str]) -> int:
    word, rest = (argv[0], argv[1:]) if argv else ("list", [])
    if word == "list" and len(rest) <= 1 and all(r.isdigit() for r in rest):
        return _list(int(rest[0]) if rest else LISTED)
    if word == "show" and len(rest) == 1:
        return _show(rest[0])
    raise SystemExit(t(*_TASK_USAGE))


def _list(limit: int) -> int:
    with shell_session(None) as session:
        store = session.runtime.deps.store
        for found in store.tasks(limit):
            events = store.events(found)
            when = time.strftime("%m-%d %H:%M", time.localtime(events[0].at)) if events else ""
            started = next((e for e in events if e.type == "run.started"), None)
            goal = str(started.payload.get("contract", {}).get("objective", "")) if started else ""
            ends = ("run.completed", "run.failed", "budget.exceeded")
            last = next((e for e in reversed(events) if e.type in ends), None)
            status = str(last.payload.get("status", "failed")) if last else "unfinished"
            print(f"{found[:8]}  {when}  {status:<10}  {goal.splitlines()[0][:60] if goal else ''}")
    return 0


def _show(prefix: str) -> int:
    with shell_session(None) as session:
        store = session.runtime.deps.store
        found = pack(store, task_id(store, prefix))
        outcome, evidence = found.outcome, found.evidence
        print(t(f"Task {found.task_id}", f"任务 {found.task_id}"))
        print(t("  Question  ", "  问题  ") + found.contract.objective)
        model, took = outcome.model or "-", outcome.duration_s
        print(
            t(
                f"  Result    {outcome.status} · model {model} · took {took}s",
                f"  结果  {outcome.status} · 模型 {model} · 用时 {took}s",
            )
        )
        print(t("  Usage     ", "  用量  ") + json.dumps(outcome.counters, ensure_ascii=False))
        if evidence.files_read:
            read = t(", ", "、").join(f.path for f in evidence.files_read)
            print(t("  Read      ", "  读过  ") + read)
        for artifact_id, role, chars in store.artifacts(found.task_id):
            size = t(f"{chars:,} chars", f"{chars:,} 字")
            print(t("  Artifact  ", "  存档  ") + f"{artifact_id[:8]}  {role}  {size}")
        print(f"\n{outcome.answer or outcome.error or t('(no answer)', '（没有回答）')}")
    return 0


def _artifact(argv: list[str]) -> int:
    """`taw artifact show 编号`: a stored large tool result or answer, in full."""
    if len(argv) != 2 or argv[0] != "show":
        raise SystemExit(
            t(
                "usage: taw artifact show ID (taw task show lists the ids)",
                "usage: taw artifact show 编号（用 taw task show 看编号）",
            )
        )
    with shell_session(None) as session:
        store = session.runtime.deps.store
        ids = [a for t in store.tasks(5_000) for a, _, _ in store.artifacts(t)]
        matches = [a for a in ids if a.startswith(argv[1])]
        found = store.get_artifact(matches[0]) if len(matches) == 1 else None
        if found is None:
            print(
                t(
                    f"No single artifact starts with {argv[1]!r}",
                    f"没有唯一以 {argv[1]!r} 开头的存档",
                ),
                file=sys.stderr,
            )
            return 1
        print(found.content)
    return 0


def _capsule(argv: list[str]) -> int:
    """`taw capsule pack 任务 [路径]` · `verify 路径` · `rerun 模型 路径` (design.md 5.18)."""
    word, rest = (argv[0], argv[1:]) if argv else ("", [])
    if word == "verify" and len(rest) == 1:
        return _verify(Path(rest[0]).expanduser())
    if word not in {"pack", "rerun"} or not rest:
        raise SystemExit(
            t(
                "usage: taw capsule pack TASK [PATH] | verify PATH | rerun MODEL PATH",
                "usage: taw capsule pack 任务编号 [路径] | verify 路径 | rerun 模型 路径",
            )
        )
    with shell_session(None) as session:
        if word == "pack":
            session.last_task = task_id(session.runtime.deps.store, rest[0])
            capsule(session, " ".join(rest[1:]))
        else:
            rerun(session, " ".join(rest))
        return 1 if session.failed else 0


def _verify(path: Path) -> int:
    try:
        found = load(path)
    except CapsuleRefused as error:
        print(t(f"Check failed: {error}", f"校验没通过：{error}"), file=sys.stderr)
        return 1
    root = found.contract.workspace_root
    changed = changed_files(found, file_hasher(root)) if root else []
    status, model = found.outcome.status, found.outcome.model
    print(
        t(
            f"Check passed: task {found.task_id} · {status} · model {model}",
            f"校验通过：任务 {found.task_id} · {status} · 模型 {model}",
        )
    )
    if changed:
        print(
            t("Files changed since packing: ", "打包后变了的文件：") + t(", ", "、").join(changed)
        )
    return 0


def _media(argv: list[str]) -> int:
    """`taw media inspect 文件`: would this file be accepted as an attachment (design.md 5.12)?"""
    if len(argv) != 2 or argv[0] != "inspect":
        raise SystemExit(t("usage: taw media inspect FILE", "usage: taw media inspect 文件"))
    path = Path(argv[1]).expanduser()
    try:
        found = inspect(path.name, path.read_bytes())
    except (AttachmentRefused, OSError) as error:
        print(t(f"Cannot be attached: {error}", f"不能作为附件：{error}"), file=sys.stderr)
        return 1
    size, digest = found.size, found.sha256[:12]
    print(
        t(
            f"Can be attached: {found.name} · {found.media_type} · {size:,} bytes · {digest}…",
            f"可以附上：{found.name} · {found.media_type} · {size:,} 字节 · {digest}…",
        )
    )
    return 0


def _shell(argv: list[str]) -> int:
    """`taw shell run [--workspace 路径] 命令 [参数…]`: one allowlisted read-only command."""
    words, root = split_workspace(argv)
    if len(words) < 2 or words[0] != "run" or root is None:
        raise SystemExit(
            t(
                "usage: taw shell run [--workspace PATH] COMMAND [ARG…] (e.g. git log -5)",
                "usage: taw shell run [--workspace 路径] 命令 [参数…]（如 git log -5）",
            )
        )
    sandbox = choose_sandbox(setting)
    found = sandbox.capabilities()
    if not found.available:
        print(
            t(
                f"No sandbox available: {found.reason} (taw executor shows how to set one up)",
                f"没有可用的沙箱：{found.reason}（taw executor 看怎么开）",
            ),
            file=sys.stderr,
        )
        return 1
    try:
        result = sandbox.run(Path(root), Command(executable=words[1], args=tuple(words[2:])))
    except (ExecutionDenied, ValueError) as error:
        print(t(f"Not run: {error}", f"没有执行：{error}"), file=sys.stderr)
        return 1
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.truncated or result.timed_out:
        cut = t("timed out", "超时") if result.timed_out else t("output cut short", "输出被截断")
        print(f"[{cut}]", file=sys.stderr)
    return result.exit_code if result.exit_code is not None else 1


def _browser_check(argv: list[str]) -> int:
    """`taw browser check 网址 '[动作…]'`: what a plan would need, without running it (5.16)."""
    if len(argv) != 2:
        raise SystemExit(
            t(
                """usage: taw browser check URL '[{"type": "inspect"}]'""",
                """usage: taw browser check 网址 '[{"type": "inspect"}]'""",
            )
        )
    with shell_session(None) as session:
        policy = session.runtime.browser.policy
        if policy is None:
            print(
                t(
                    "No allowed sites set yet (TAW_BROWSER_ALLOWED_ORIGINS)",
                    "还没设允许的网站（TAW_BROWSER_ALLOWED_ORIGINS）",
                ),
                file=sys.stderr,
            )
            return 1
        try:
            plan = BrowserPlan.model_validate(
                {"start_url": argv[0], "actions": json.loads(argv[1])}
            )
            found = policy.evaluate(plan)
        except (BrowserRefused, ValueError) as error:
            print(t(f"Not allowed: {error}", f"不允许：{error}"), file=sys.stderr)
            return 1
    need = (
        t("needs approval", "要人审批")
        if found.requires_approval
        else t("no approval needed", "不用审批")
    )
    origin, risk, digest = found.start_origin, found.risk, found.plan_hash[:12]
    print(
        t(
            f"Allowed: {origin} · risk {risk} · {need} · plan {digest}…",
            f"允许：{origin} · 风险 {risk} · {need} · 计划 {digest}…",
        )
    )
    for step in found.actions:
        print(f"  {json.dumps(step, ensure_ascii=False)}")
    return 0


TASKS: dict[str, Handler] = {
    "task": _task,
    "artifact": _artifact,
    "capsule": _capsule,
    "media": _media,
    "shell": _shell,
    "browser check": _browser_check,
}
