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

COMMANDS = {
    "/new": "开始新对话",
    "/chats": "看保存的对话（终端和网页共用）",
    "/history": "同 /chats",
    "/switch": "载入一个保存的对话：序号",
    "/continue": "载入对话并显示上一问；不带序号就是最近一个",
    "/delete": "从列表删除对话：序号 --yes",
    "/workspace": "换工作区：路径，或 off",
    "/files": "看工作区里的文件；可加关键字",
    "/resume": "继续被打断的任务",
    "/permissions": "文件权限：observe / propose / execute-safe",
    "/actions": "看文件修改记录",
    "/rollback": "撤销一处已写入的修改",
    "/memory": "看记住了什么；on|off；yes|no 编号",
    "/remember": "记住一句话",
    "/forget": "忘掉一条记忆",
    "/skills": "看技能；on|off [包名]；yes|no 编号；undo 名字",
    "/instructions": "看项目规则",
    "/work": "改文件模式提问",
    "/research": "查证模式提问",
    "/docs": "写文档模式提问",
    "/attach": "附一个文件随下一个问题发出",
    "/attachments": "看待发送的附件；clear 清空",
    "/model": "看模型和战绩；固定一个；auto",
    "/provider": "服务商档案：list / save / use / show / remove",
    "/good": "上一个回答答得好",
    "/bad": "上一个回答答得不好",
    "/tools": "看工具目录",
    "/mcp": "看 MCP 服务；add / add-readonly / remove",
    "/doctor": "环境诊断（不联网）",
    "/context": "看上下文用了多少",
    "/status": "看本次会话的用量",
    "/clear": "清屏",
    "/help": "列出命令",
    "/exit": "退出",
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
                    yield Completion(name, start_position=-len(text), display_meta=meta)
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


HINT = "Enter 发送 · Ctrl+J 换行 · ↑↓ 历史 · Tab 补全 / 命令和 @ 文件 · Ctrl+D 退出"
