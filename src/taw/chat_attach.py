"""Attachments in the terminal: `/attach PATH` and `/attachments [clear]` (design.md 5.12).

Files wait here and go with the next question, then the list is empty again.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from taw.domain.attachments import MAX_ATTACHMENTS, AttachmentRefused, check_set
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session

KINDS = {"text": ("text", "文本"), "image": ("image", "图片"), "document": ("PDF", "PDF")}


def _about(name: str, kind: str, size: int) -> str:
    label = t(*KINDS[kind]) if kind in KINDS else kind
    return t(f"{name} ({label}, {size:,} bytes)", f"{name}（{label}，{size:,} 字节）")


def attach(session: Session, arg: str) -> None:
    store = session.runtime.deps.attachments
    if not arg:
        session.say(
            t(
                "Usage: /attach PATH (a text file, a PDF, or a PNG / JPEG / WebP image)",
                "用法：/attach 文件路径（文本文件或 PNG / JPEG / WebP 图片）",
            ),
            "red",
        )
        return
    if store is None:
        session.say(t("Files cannot be attached here.", "这里不能附文件。"), "red")
        return
    path = Path(arg.strip().strip("'\"")).expanduser()
    try:
        if not path.is_file():
            raise AttachmentRefused(t(f"No such file: {path}", f"找不到这个文件：{path}"))
        added = store.add(path.name, path.read_bytes())
        check_set((*session.files, added))
    except (AttachmentRefused, OSError) as error:
        session.say(t(f"Not attached: {error}", f"没附上：{error}"), "red")
        return
    session.files.append(added)
    about, count = _about(added.name, added.kind, added.size), len(session.files)
    session.say(
        t(
            f"Attached {about}; it goes with the next question · {count}/{MAX_ATTACHMENTS}",
            f"已附上 {about}，随下一个问题发出 · {count}/{MAX_ATTACHMENTS}",
        ),
        "dim",
    )


def attachments(session: Session, arg: str) -> None:
    if arg == "clear":
        session.files.clear()
        session.say(t("Cleared the attachments waiting to be sent.", "已清空待发送的附件。"), "dim")
        return
    if not session.files:
        session.say(
            t(
                "No attachments waiting. Add one with /attach PATH.",
                "没有待发送的附件。用 /attach 文件路径 添加。",
            ),
            "dim",
        )
        return
    session.say(t("Attachments going with the next question:", "随下一个问题发出的附件："), "dim")
    for item in session.files:
        session.say(f"  {_about(item.name, item.kind, item.size)}")
    session.say(t("Clear them: /attachments clear", "清空：/attachments clear"), "dim")
