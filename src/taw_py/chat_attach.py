"""Attachments in the terminal: `/attach 路径` and `/attachments [clear]` (agent.md 5.12).

Files wait here and go with the next question, then the list is empty again.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from taw_py.domain.attachments import MAX_ATTACHMENTS, AttachmentRefused, check_set

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

KINDS = {"text": "文本", "image": "图片", "document": "PDF"}


def attach(session: ChatSession, arg: str) -> None:
    store = session.runtime.deps.attachments
    if not arg:
        session.say("用法：/attach 文件路径（文本文件或 PNG / JPEG / WebP 图片）", "red")
        return
    if store is None:
        session.say("这里不能附文件。", "red")
        return
    path = Path(arg.strip().strip("'\"")).expanduser()
    try:
        if not path.is_file():
            raise AttachmentRefused(f"找不到这个文件：{path}")
        added = store.add(path.name, path.read_bytes())
        check_set((*session.files, added))
    except (AttachmentRefused, OSError) as error:
        session.say(f"没附上：{error}", "red")
        return
    session.files.append(added)
    session.say(f"已附上 {added.name}（{KINDS[added.kind]}，{added.size:,} 字节），随下一个问题发出"
                f" · {len(session.files)}/{MAX_ATTACHMENTS}", "dim")  # fmt: skip


def attachments(session: ChatSession, arg: str) -> None:
    if arg == "clear":
        session.files.clear()
        session.say("已清空待发送的附件。", "dim")
        return
    if not session.files:
        session.say("没有待发送的附件。用 /attach 文件路径 添加。", "dim")
        return
    session.say("随下一个问题发出的附件：", "dim")
    for item in session.files:
        session.say(f"  {item.name}（{KINDS[item.kind]}，{item.size:,} 字节）")
    session.say("清空：/attachments clear", "dim")
