"""What the interactive terminal shows: welcome, live steps and a per-turn summary.

Pure text functions plus a small spinner; `chat.py` owns the loop. Labels are
Chinese because the terminal is the user's (design.md 5.5).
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
from taw.check_view import checked
from taw.domain.events import Event

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_CODES = {"amber": "38;5;214", "cyan": "36", "dim": "2", "green": "32", "red": "31"}


def use_color(stream: TextIO) -> bool:
    return stream.isatty() and "NO_COLOR" not in os.environ


def paint(text: str, tone: str, color: bool) -> str:
    return f"\033[{_CODES[tone]}m{text}\033[0m" if color else text


def welcome(rows: Mapping[str, str], color: bool) -> str:
    width = min(72, max(40, shutil.get_terminal_size().columns - 2))
    rule = paint("─" * width, "dim", color)
    lines = [paint("◆ TAW 对话", "amber", color), rule]
    lines += [f"{paint(pad(key, 8), 'dim', color)}{value}" for key, value in rows.items()]
    tip = "直接输入问题；/help 看命令；Ctrl+C 打断当前任务；Ctrl+D 退出"
    lines += [rule, paint(tip, "dim", color)]
    return "\n".join(lines) + "\n"


def pad(text: str, columns: int) -> str:
    """Left-justify by terminal columns; CJK characters take two."""
    width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    return text + " " * max(1, columns - width)


HELP = """/new              开始新对话（忘掉前面的问答）
/chats            看保存的对话（终端和网页共用）；/history 同
/switch 序号      载入对话；/continue [序号] 载入并显示上一问；/delete 序号 --yes 从列表删除
/workspace 路径    换工作区；/workspace off 不用工作区
/resume           继续上一个被打断的任务
/permissions 档位  文件权限：observe 只读 / propose 修改需批准 / execute-safe
/actions          看这个工作区的文件修改记录
/rollback 编号     撤销一处已写入的修改
/memory           看记住了什么；/memory on|off 开关；/memory yes|no 编号 决定待定的
/remember 文本     记住一句话（前面可加 全局、做法|知识|经历）
/forget 编号       忘掉一条记忆
/skills           看技能；/skills on|off [包名] 开关；/skills yes|no 编号 决定待定的
/skills undo 名字  撤销技能当前版本，回到上一版
/instructions     看这个工作区每个任务都会带上的项目规则
/work 任务        按改文件的方式做（带上软件工程技能）；/research 任务 查证；/docs 任务 写文档
/attach 路径       附一个文件（文本或图片），随下一个问题发出
/attachments      看待发送的附件；/attachments clear 清空
/model            看有哪些模型和各自的战绩；/model 名字 固定一个；/model auto 交回自动
/good  /bad       评价上一个回答（会影响以后自动选模型）
/provider [use 名] 看服务商档案；save 名 存当前设置；use 名 切换；remove 名 --yes 删除
/files [关键字]   看工作区文件；/tools 工具目录；/mcp 看或增删 MCP 服务；/doctor 环境诊断
/computer         看受控浏览器的状态和最近执行
/agents [甲 | 乙]  看多 Agent 状态；带子任务时分给最多 3 个只读助手同时做
/capsule [路径]   把上一个问题打包成工作胶囊（不含密钥，带校验码）
/rerun 模型 [胶囊] 用另一个模型重跑上一个问题或胶囊，并对比结果和花费
/context          看上下文用了多少
/status           看本次会话的用量
/clear            清屏
/help             显示这些命令
/exit             退出"""


def _read_label(args: Mapping[str, Any]) -> str:
    start, end = args.get("start_line", 1), args.get("end_line")
    span = f" 第 {start}-{end} 行" if end else (f" 从第 {start} 行起" if start != 1 else "")
    return f"读取 {args.get('path', '')}{span}"


_LABELS: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "list_workspace_files": lambda _a: "查看工作区有哪些文件",
    "read_workspace_file": _read_label,
    "aggregate_table": lambda a: (
        f"汇总 {a.get('path', '')} 的 {a.get('column') or '行数'}（{a.get('op', '')}）"
    ),
    "count_lines": lambda a: f"统计 {a.get('path', '')} 里含「{a.get('contains', '')}」的行数",
    "search_workspace": lambda a: f"搜索「{a.get('query', '')}」",
    "read_artifact": lambda _a: "翻看之前的长结果（下一页）",
    "propose_file_write": lambda a: f"提议写入 {a.get('path', '')}",
    "propose_file_edit": lambda a: f"提议修改 {a.get('path', '')}",
    "propose_memory": lambda a: f"提议记住：{str(a.get('content', ''))[:60]}",
    "recall_memory": lambda a: f"查找记忆「{a.get('query', '')}」",
    "propose_skill": lambda a: f"提议技能「{a.get('name', '')}」：{str(a.get('title', ''))[:40]}",
}


def tool_label(name: str, args: Mapping[str, Any]) -> str:
    """One line a person can read: what the agent is doing with which file."""
    if name in _LABELS:
        return _LABELS[name](args)
    if name.startswith("mcp_"):
        return f"调用外部工具 {name.removeprefix('mcp_')}"
    return f"调用 {name}"


_PHASES: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "run.started": lambda p: "从断点继续" if p.get("resumed") else "开始任务",
    "model.requested": lambda p: f"请求模型（第 {p.get('call', '?')} 次）",
    "run.completed": lambda _p: "任务已完成",
    "run.failed": lambda _p: "任务失败",
    "budget.exceeded": lambda _p: "超出预算，已停止",
    "approval.requested": lambda p: f"等待你批准 {len(p.get('action_ids', []))} 处文件修改",
}
_RESOLVED = {
    "verified": "已写入并核对",
    "rejected": "你拒绝了修改",
    "stale": "没写入（文件在提议后变了）",
    "failed": "写入失败",
    "proposed": "还没决定，未写入",
}


def step(event: Event) -> tuple[str, str] | None:
    """(kind, text) for what a person sees of a run: tool, failed, compacted or phase."""
    payload = event.payload
    if event.type == "tool.called":
        return "tool", tool_label(str(payload.get("name", "")), payload.get("input") or {})
    if event.type == "tool.completed" and payload.get("failed"):
        return "failed", f"没成功：{str(payload.get('error', ''))[:160]}"
    if event.type in _PHASES:
        return "phase", _PHASES[event.type](payload)
    if event.type in MODEL_NOTES:  # the provider changed or the network dropped (9.63, 9.64)
        return MODEL_NOTES[event.type](payload)
    return _noted(event)


def _noted(event: Event) -> tuple[str, str] | None:
    """What the runtime did on its own: compaction, recalled memory, a settled file change."""
    payload = event.payload
    if event.type == "context.compacted" and payload.get("cleared"):
        return "compacted", f"收起了 {len(payload['cleared'])} 个旧的工具结果，给新内容腾地方"
    if event.type == "memory.recalled":
        return "memory", f"带上了 {len(payload.get('memory_ids', []))} 条你批准过的记忆"
    if event.type == "answer.checked":
        return checked(payload)
    if event.type == "skill.selected":
        return "memory", _skills_line(payload)
    if event.type == "action.resolved":
        status = str(payload.get("status", ""))
        kind = "tool" if status == "verified" else "failed"
        return kind, f"{_RESOLVED.get(status, status)}：{payload.get('path', '')}"
    return None


def _skills_line(payload: Mapping[str, Any]) -> str:
    parts = []
    names = [str(s.get("name", "")) for s in payload.get("skills", [])]
    if names:
        parts.append(f"带上技能：{'、'.join(names)}")
    if payload.get("rules"):
        parts.append(f"按项目规则（{'、'.join(payload['rules'])}）")
    mode = {"work": "改文件", "research": "查证", "docs": "写文档"}.get(str(payload.get("mode")))
    if mode:
        parts.insert(0, f"{mode}模式")
    return "；".join(parts)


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
        return "正在思考"
    if event.type == "tool.called":
        return "正在执行"
    return None


def tokens(value: int) -> str:
    return f"{value / 1000:.1f}k" if value >= 1000 else str(value)


def summary(status: str, counters: Mapping[str, int], seconds: float) -> str:
    """The grey line under an answer: calls, tokens (and cache share), time."""
    head = {"completed": "✓ 完成", "budget_exceeded": "! 超出预算"}.get(status, "✗ 失败")
    used = counters.get("input_tokens", 0)
    cached = counters.get("cached_input_tokens", 0)
    share = f"，缓存命中 {cached * 100 // used}%" if used else ""
    calls = f"模型 {counters.get('model_calls', 0)} 次 · 工具 {counters.get('tool_calls', 0)} 次"
    return (
        f"{head} · {calls}"
        f" · 输入 {tokens(used)} Token{share} · 输出 {tokens(counters.get('output_tokens', 0))}"
        f" · {seconds:.1f} 秒"
    )


def context_panel(last_input: int, limit: int, turns: int, color: bool) -> str:
    """How full the context window was on the latest call, as a meter."""
    share = min(last_input / limit, 1.0) if limit else 0.0
    filled = round(share * 20)
    meter = "█" * filled + "░" * (20 - filled)
    health = "空间充足" if share < 0.5 else "用了一半以上" if share < 0.85 else "接近上限"
    tone = "green" if share < 0.5 else "amber" if share < 0.85 else "red"
    return "\n".join(
        [
            f"上下文  {paint(meter, tone, color)}  {share * 100:.1f}%  {health}",
            f"  最近一次请求 {tokens(last_input)} / {tokens(limit)} Token",
            f"  对话里记着 {turns} 轮问答（最多 8 轮，只带问题和回答）",
            "  快满时安全网会收起旧的只读工具结果，需要时 Agent 会重新读取",
        ]
    )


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
                self._stream.write(f"\r\033[2K{SPINNER[frame % 10]} {self._label} · {seconds} 秒")
                self._stream.flush()
            frame += 1
