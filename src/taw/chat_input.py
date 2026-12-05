"""The terminal's input box, after TAW's: a status line under the prompt, Tab
completion for / commands and @ workspace files, Ctrl+J for a new line, and
history kept across sessions (design.md 5.5).

Off a terminal (pipes, tests) it falls back to plain `input()`.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.styles import Style

from taw.adapters.workspace import Workspace
from taw.i18n import t

COMMANDS: dict[str, tuple[str, str]] = {
    "/new": ("start a new conversation", "开始新对话"),
    "/chats": (
        "saved conversations (terminal and page share them)",
        "看保存的对话（终端和网页共用）",
    ),
    "/history": ("same as /chats", "同 /chats"),
    "/switch": ("load a saved conversation: N", "载入一个保存的对话：序号"),
    "/continue": (
        "load a conversation and show the last question; no N means the latest",
        "载入对话并显示上一问；不带序号就是最近一个",
    ),
    "/delete": ("remove a conversation from the list: N --yes", "从列表删除对话：序号 --yes"),
    "/workspace": ("change the workspace: a path, or off", "换工作区：路径，或 off"),
    "/files": ("files in the workspace; may add a word", "看工作区里的文件；可加关键字"),
    "/resume": ("continue an interrupted task", "继续被打断的任务"),
    "/permissions": (
        "file access: observe / propose / execute-safe",
        "文件权限：observe / propose / execute-safe",
    ),
    "/actions": ("file change history", "看文件修改记录"),
    "/rollback": ("undo a written change", "撤销一处已写入的修改"),
    "/memory": ("what is remembered; on|off; yes|no ID", "看记住了什么；on|off；yes|no 编号"),
    "/remember": ("remember a sentence", "记住一句话"),
    "/forget": ("forget a memory", "忘掉一条记忆"),
    "/skills": (
        "skills; on|off [pack]; yes|no ID; undo NAME",
        "看技能；on|off [包名]；yes|no 编号；undo 名字",
    ),
    "/instructions": ("project rules", "看项目规则"),
    "/work": ("ask in change-files mode", "改文件模式提问"),
    "/research": ("ask in research mode", "查证模式提问"),
    "/docs": ("ask in docs mode", "写文档模式提问"),
    "/attach": ("attach a file to the next question", "附一个文件随下一个问题发出"),
    "/attachments": ("attachments to be sent; clear empties them", "看待发送的附件；clear 清空"),
    "/model": ("models and their record; pin one; auto", "看模型和战绩；固定一个；auto"),
    "/provider": (
        "provider profiles: list / save / use / show / remove",
        "服务商档案：list / save / use / show / remove",
    ),
    "/good": ("the last answer was good", "上一个回答答得好"),
    "/bad": ("the last answer was bad", "上一个回答答得不好"),
    "/tools": ("the tool list", "看工具目录"),
    "/mcp": (
        "MCP servers; add / add-readonly / remove",
        "看 MCP 服务；add / add-readonly / remove",
    ),
    "/doctor": ("environment check (offline)", "环境诊断（不联网）"),
    "/context": ("how much of the context is used", "看上下文用了多少"),
    "/status": ("usage in this session", "看本次会话的用量"),
    "/lang": ("interface language: en or zh", "界面语言：en 或 zh"),
    "/clear": ("clear the screen", "清屏"),
    "/help": ("list the commands", "列出命令"),
    "/exit": ("leave", "退出"),
}
MAX_FILE_MATCHES = 30
STYLE = Style.from_dict(
    {
        "prompt": "fg:#d7875f bold",
        "bottom-toolbar": "noreverse fg:#8a8a8a",
        "bottom-toolbar.key": "fg:#bcbcbc",
    }
)
Toolbar = Callable[[], StyleAndTextTuples]


class ChatCompleter(Completer):
    """`/` completes commands; `@` completes workspace file paths."""

    def __init__(self, workspace: Callable[[], str | None]) -> None:
        self._workspace = workspace
        self._files: tuple[str | None, list[str]] = (None, [])

    def get_completions(self, document: Document, _event: CompleteEvent) -> Iterable[Completion]:
        text = document.text_before_cursor
        if text.startswith("/") and " " not in text:
            for name, meta in COMMANDS.items():
                if name.startswith(text):
                    yield Completion(name, start_position=-len(text), display_meta=t(*meta))
            return
        word = document.get_word_before_cursor(WORD=True)
        if not word.startswith("@"):
            return
        needle = word[1:].casefold()
        matches = [path for path in self._paths() if needle in path.casefold()]
        for path in matches[:MAX_FILE_MATCHES]:
            yield Completion(f"@{path}", start_position=-len(word))

    def _paths(self) -> list[str]:
        root = self._workspace()
        if root is None:
            return []
        if self._files[0] != root:  # listed once per workspace
            files = Workspace(root).list_files()
            self._files = (root, [str(f["path"]) for f in files])
        return self._files[1]


def _bindings() -> KeyBindings:
    keys = KeyBindings()

    @keys.add("c-j")
    def _newline(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    return keys


def _history(home: Path) -> FileHistory:
    path = home / "chat-history"
    path.touch(mode=0o600, exist_ok=True)
    os.chmod(path, 0o600)  # questions can be private
    return FileHistory(str(path))


def make_reader(
    home: Path, toolbar: Toolbar, workspace: Callable[[], str | None], **io: Any
) -> Callable[[str], str]:
    """A `read(prompt)` for the chat loop: the full box on a terminal, `input` otherwise.

    `io` passes `input` / `output` through to prompt_toolkit (tests drive it that way).
    """
    if not io and not (sys.stdin.isatty() and sys.stdout.isatty()):
        return input
    session: PromptSession[str] = PromptSession(
        **io,
        history=_history(home),
        completer=ChatCompleter(workspace),
        complete_while_typing=True,
        key_bindings=_bindings(),
        bottom_toolbar=toolbar,
        prompt_continuation=lambda width, _line, _soft: "│ ".rjust(width),
        style=STYLE,
    )
    return lambda _prompt: session.prompt([("class:prompt", "› ")])


def hint() -> str:
    """The keys, under the status line."""
    return t(
        "Enter sends · Ctrl+J new line · ↑↓ history · Tab completes / commands and @ files"
        " · Ctrl+D leaves",
        "Enter 发送 · Ctrl+J 换行 · ↑↓ 历史 · Tab 补全 / 命令和 @ 文件 · Ctrl+D 退出",
    )
