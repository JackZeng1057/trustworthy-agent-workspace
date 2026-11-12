"""`/capsule` and `/rerun`: pack the last task, run it again on another model (5.18).

`/capsule [路径]` saves the last task as a sealed capsule. `/rerun 模型 [胶囊路径]`
runs the last task (or a saved capsule) again on that model, read-only, and
shows both runs side by side. A rerun is not added to the conversation.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from taw_py.capsules.service import load, pack, prepare_rerun, save
from taw_py.chat_run import watched
from taw_py.chat_view import Spinner, pad
from taw_py.domain.capsule import CapsuleRefused, WorkCapsule, compared
from taw_py.domain.contract import on_behalf_of
from taw_py.harness.graph import run_contract
from taw_py.runtime import home_dir

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

_LABELS = {"model": "模型", "status": "结果", "input tokens": "输入 Token",
           "uncached input": "未命中缓存", "output tokens": "输出 Token", "model calls": "模型调用",
           "tool calls": "工具调用", "seconds": "用时（秒）", "answer chars": "回答字数",
           "output check failures": "输出检查未过"}  # fmt: skip


def _home() -> Path:
    return home_dir() / "capsules"


def capsule(session: ChatSession, arg: str) -> None:
    if not session.last_task:
        session.say("还没有做完的问题可以打包。先问一个问题。", "dim")
        return
    try:
        packed = pack(session.runtime.deps.store, session.last_task)
    except CapsuleRefused as error:
        session.say(f"没打包成：{error}", "red")
        return
    target = Path(arg).expanduser() if arg else _home() / f"{packed.task_id}.json"
    save(packed, target)
    files = len(packed.evidence.files_read)
    session.say(f"已保存工作胶囊：{target}", "dim")
    session.say(f"  结果 {packed.outcome.status} · 模型 {packed.outcome.model or '-'} · "
                f"读过 {files} 个文件 · 校验码 {packed.content_hash[:12]}…")  # fmt: skip
    session.say("  不含密钥和工具输出；用 /rerun 模型名 路径 换模型重跑。", "dim")


def rerun(session: ChatSession, arg: str) -> None:
    model, _, where = arg.partition(" ")
    if not model:
        names = "、".join(session.runtime.fabric.model_ids())
        session.say(f"用法：/rerun 模型名 [胶囊路径]（可用模型：{names}）", "dim")
        return
    try:
        original = load(Path(where.strip()).expanduser()) if where.strip() else _last(session)
        contract, changed = prepare_rerun(original, model, session.runtime.fabric.model_ids())
    except CapsuleRefused as error:
        session.say(f"没有重跑：{error}", "red")
        return
    if changed:
        session.say(f"注意：这些文件在打包后变了，结果可能不同：{'、'.join(changed[:10])}", "amber")
    session.say(f"用 {model} 重跑（只读，不进对话记录）……", "dim")
    contract = on_behalf_of(contract, session.runtime.principal)
    task_id = str(uuid.uuid4())
    deps, saver = session.runtime.deps, session.runtime.saver
    spinner = Spinner()
    work = lambda: run_contract(contract, deps, saver, task_id)  # noqa: E731
    result = watched(session, task_id, spinner, work)
    spinner.stop()
    if result is None:
        session.say("已打断重跑。", "amber")
        return
    _table(session, original, pack(deps.store, task_id))


def _last(session: ChatSession) -> WorkCapsule:
    if not session.last_task:
        raise CapsuleRefused("还没有做完的问题；或者给出胶囊路径")
    return pack(session.runtime.deps.store, session.last_task)


def _table(session: ChatSession, original: WorkCapsule, again: WorkCapsule) -> None:
    session.say(f"\n{pad('', 14)}{pad('原来', 24)}重跑", "dim")
    for label, before, after in compared(original.outcome, again.outcome):
        session.say(f"{pad(_LABELS[label], 14)}{pad(before[:22], 24)}{after[:40]}")
    session.say(f"\n重跑的回答：\n{again.outcome.answer or again.outcome.error}\n")
