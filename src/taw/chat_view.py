"""What the interactive terminal shows: welcome, live steps and a per-turn summary.

Pure text functions plus a small spinner; `chat.py` owns the loop. The words themselves,
in English and Chinese, are in `chat_view_text.py` (design.md 5.5, 9.74).
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping
from typing import Any, TextIO

from taw.chat_notes import MODEL_NOTES
from taw.chat_view_text import (
    PHASES,
    context_lines,
    helpers_done,
    resolved,
    skills_line,
    summary,
    tokens,
    tool_label,
)
from taw.check_view import checked
from taw.domain.events import Event
from taw.i18n import lang, t

__all__ = ["context_panel", "step", "step_line", "summary", "tokens", "tool_label"]

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_CODES = {"amber": "38;5;214", "cyan": "36", "dim": "2", "green": "32", "red": "31"}


def use_color(stream: TextIO) -> bool:
    return stream.isatty() and "NO_COLOR" not in os.environ


def paint(text: str, tone: str, color: bool) -> str:
    return f"\033[{_CODES[tone]}m{text}\033[0m" if color else text


def welcome(rows: Mapping[str, str], color: bool) -> str:
    width = min(72, max(40, shutil.get_terminal_size().columns - 2))
    rule = paint("─" * width, "dim", color)
    lines = [paint(t("◆ TAW chat", "◆ TAW 对话"), "amber", color), rule]
    lines += [
        f"{paint(pad(key, 8 if lang() == 'zh' else 12), 'dim', color)}{value}"
        for key, value in rows.items()
    ]
    tip = t(
        "Type a question; /help for commands; Ctrl+C stops the task; Ctrl+D leaves",
        "直接输入问题；/help 看命令；Ctrl+C 打断当前任务；Ctrl+D 退出",
    )
    lines += [rule, paint(tip, "dim", color)]
    return "\n".join(lines) + "\n"


def pad(text: str, columns: int) -> str:
    """Left-justify by terminal columns; CJK characters take two."""
    width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    return text + " " * max(1, columns - width)


def step(event: Event) -> tuple[str, str] | None:
    """(kind, text) for what a person sees of a run: tool, failed, compacted or phase."""
    payload = event.payload
    if event.type == "tool.called":
        return "tool", tool_label(str(payload.get("name", "")), payload.get("input") or {})
    if event.type == "tool.completed" and payload.get("failed"):
        error = str(payload.get("error", ""))[:160]
        return "failed", t(f"Did not work: {error}", f"没成功：{error}")
    if event.type in PHASES:
        return "phase", PHASES[event.type](payload)
    if event.type in MODEL_NOTES:  # the provider changed or the network dropped (9.63, 9.64)
        return MODEL_NOTES[event.type](payload)
    return _noted(event)


_SAID: dict[str, tuple[str, Callable[[Mapping[str, Any]], str]]] = {
    "helpers.finished": ("helpers", helpers_done),
    "skill.selected": ("memory", skills_line),
}


def _noted(event: Event) -> tuple[str, str] | None:
    """What the runtime did on its own: compaction, recalled memory, a settled file change."""
    payload = event.payload
    if event.type == "context.compacted" and payload.get("cleared"):
        n = len(payload["cleared"])
        return "compacted", t(
            f"Folded away {n} old tool result(s) to make room",
            f"收起了 {n} 个旧的工具结果，给新内容腾地方",
        )
    if event.type == "memory.recalled":
        n = len(payload.get("memory_ids", []))
        return "memory", t(
            f"Brought {n} memory note(s) you approved", f"带上了 {n} 条你批准过的记忆"
        )
    if event.type == "answer.checked":
        return checked(payload)
    if event.type in _SAID:
        kind, said = _SAID[event.type]
        return kind, said(payload)
    if event.type == "action.resolved":
        status = str(payload.get("status", ""))
        kind = "tool" if status == "verified" else "failed"
        return kind, resolved(status, str(payload.get("path", "")))
    return None


def step_line(event: Event) -> str | None:
    """The terminal's permanent line for a step; None for the rest."""
    found = step(event)
    if found is None or found[0] == "phase":  # the spinner already says what phase it is
        return None
    kind, text = found
    if event.type == "action.resolved":
        return f"  {'✓' if kind == 'tool' else '·'} {text}"
    if kind == "switched":
        return f"  ! {text}"
    return f"    ✗ {text}" if kind == "failed" else f"  · {text}"


def status_label(event: Event) -> str | None:
    """What the spinner says while waiting after this event."""
    if event.type in {
        "run.started",
        "model.requested",
        "tool.completed",
        "context.compacted",
        "action.resolved",
    }:
        return t("Thinking", "正在思考")
    if event.type == "tool.called":
        return t("Working", "正在执行")
    return None


def context_panel(last_input: int, limit: int, turns: int, color: bool) -> str:
    """How full the context window was on the latest call, as a meter."""
    share = min(last_input / limit, 1.0) if limit else 0.0
    filled = round(share * 20)
    meter = "█" * filled + "░" * (20 - filled)
    health, lines = context_lines(share, last_input, limit, turns)
    tone = "green" if share < 0.5 else "amber" if share < 0.85 else "red"
    head = f"{t('Context', '上下文')}  {paint(meter, tone, color)}  {share * 100:.1f}%  {health}"
    return "\n".join([head, *lines])


class Spinner:
    """One redrawn status line on a terminal; plain lines elsewhere. Thread-safe."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream or sys.stderr
        self._tty = self._stream.isatty()
        self._label = ""
        self._started = time.monotonic()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, label: str) -> None:
        self._started = time.monotonic()
        self._label = label
        self.resume()

    def resume(self) -> None:
        """Draw again after `pause`, keeping the elapsed time."""
        if self._tty and self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()

    def pause(self) -> None:
        """Stop drawing and clear the line, so other text can be written."""
        self.stop()

    def set(self, label: str) -> None:
        self._label = label

    def print(self, line: str) -> None:
        """Write a permanent line above the spinner."""
        with self._lock:
            self._stream.write(("\r\033[2K" if self._tty else "") + line + "\n")
            self._stream.flush()

    def stop(self) -> float:
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None
        with self._lock:
            if self._tty:
                self._stream.write("\r\033[2K")
                self._stream.flush()
        return time.monotonic() - self._started

    def _spin(self) -> None:
        frame = 0
        while not self._stop.wait(0.08):
            seconds = int(time.monotonic() - self._started)
            with self._lock:
                self._stream.write(
                    f"\r\033[2K{SPINNER[frame % 10]} {self._label} · {seconds} {t('s', '秒')}"
                )
                self._stream.flush()
            frame += 1
