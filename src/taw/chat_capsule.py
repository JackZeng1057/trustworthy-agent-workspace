"""`/capsule` and `/rerun`: pack the last task, run it again on another model (5.18).

`/capsule [PATH]` saves the last task as a sealed capsule. `/rerun MODEL [CAPSULE]`
runs the last task (or a saved capsule) again on that model, read-only, and
shows both runs side by side. A rerun is not added to the conversation.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from taw.capsules.service import load, pack, prepare_rerun, save
from taw.chat_run import watched
from taw.chat_view import Spinner, pad
from taw.domain.capsule import CapsuleRefused, WorkCapsule, compared
from taw.domain.contract import on_behalf_of
from taw.harness.graph import run_contract
from taw.i18n import t
from taw.runtime_settings import home_dir

if TYPE_CHECKING:
    from taw.chat_session import Session

_LABELS = {  # English labels are the keys themselves
    "model": "模型",
    "status": "结果",
    "input tokens": "输入 Token",
    "uncached input": "未命中缓存",
    "output tokens": "输出 Token",
    "model calls": "模型调用",
    "tool calls": "工具调用",
    "seconds": "用时（秒）",
    "answer chars": "回答字数",
    "output check failures": "输出检查未过",
}


def _label(key: str) -> str:
    return t(key, _LABELS.get(key, key))


def _home() -> Path:
    return home_dir() / "capsules"


def capsule(session: Session, arg: str) -> None:
    if not session.last_task:
        session.say(
            t(
                "No finished question to pack yet. Ask one first.",
                "还没有做完的问题可以打包。先问一个问题。",
            ),
            "dim",
        )
        return
    try:
        packed = pack(session.runtime.deps.store, session.last_task)
    except CapsuleRefused as error:
        session.say(t(f"Not packed: {error}", f"没打包成：{error}"), "red")
        return
    target = Path(arg).expanduser() if arg else _home() / f"{packed.task_id}.json"
    save(packed, target)
    files = len(packed.evidence.files_read)
    session.say(t(f"Saved the work capsule: {target}", f"已保存工作胶囊：{target}"), "dim")
    status, model, digest = (
        packed.outcome.status,
        packed.outcome.model or "-",
        packed.content_hash[:12],
    )
    session.say(
        t(
            f"  result {status} · model {model} · read {files} files · checksum {digest}…",
            f"  结果 {status} · 模型 {model} · 读过 {files} 个文件 · 校验码 {digest}…",
        )
    )
    session.say(
        t(
            "  No keys or tool output inside; /rerun MODEL PATH reruns it on another model.",
            "  不含密钥和工具输出；用 /rerun 模型名 路径 换模型重跑。",
        ),
        "dim",
    )


def rerun(session: Session, arg: str) -> None:
    model, _, where = arg.partition(" ")
    if not model:
        names = t(", ", "、").join(session.runtime.fabric.model_ids())
        session.say(
            t(
                f"Usage: /rerun MODEL [CAPSULE] (models: {names})",
                f"用法：/rerun 模型名 [胶囊路径]（可用模型：{names}）",
            ),
            "dim",
        )
        return
    try:
        original = load(Path(where.strip()).expanduser()) if where.strip() else _last(session)
        contract, changed = prepare_rerun(original, model, session.runtime.fabric.model_ids())
    except CapsuleRefused as error:
        session.say(t(f"Not rerun: {error}", f"没有重跑：{error}"), "red")
        return
    if changed:
        listed = t(", ", "、").join(changed[:10])
        session.say(
            t(
                f"Note: these files changed after packing, so results may differ: {listed}",
                f"注意：这些文件在打包后变了，结果可能不同：{listed}",
            ),
            "amber",
        )
    session.say(
        t(
            f"Rerunning on {model} (read-only, not added to the conversation)…",
            f"用 {model} 重跑（只读，不进对话记录）……",
        ),
        "dim",
    )
    contract = on_behalf_of(contract, session.runtime.principal)
    task_id = str(uuid.uuid4())
    deps, saver = session.runtime.deps, session.runtime.saver
    spinner = Spinner()
    work = lambda: run_contract(contract, deps, saver, task_id)  # noqa: E731
    result = watched(session, task_id, spinner, work)
    spinner.stop()
    if result is None:
        session.say(t("Rerun stopped.", "已打断重跑。"), "amber")
        return
    _table(session, original, pack(deps.store, task_id))


def _last(session: Session) -> WorkCapsule:
    if not session.last_task:
        raise CapsuleRefused(
            t(
                "No finished question yet; or give a capsule path",
                "还没有做完的问题；或者给出胶囊路径",
            )
        )
    return pack(session.runtime.deps.store, session.last_task)


def _table(session: Session, original: WorkCapsule, again: WorkCapsule) -> None:
    session.say(f"\n{pad('', 22)}{pad(t('Before', '原来'), 24)}{t('Rerun', '重跑')}", "dim")
    for label, before, after in compared(original.outcome, again.outcome):
        session.say(f"{pad(_label(label), 22)}{pad(before[:22], 24)}{after[:40]}")
    answer = again.outcome.answer or again.outcome.error
    session.say(t(f"\nThe rerun's answer:\n{answer}\n", f"\n重跑的回答：\n{answer}\n"))
