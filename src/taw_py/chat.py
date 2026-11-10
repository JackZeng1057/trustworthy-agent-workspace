"""Interactive terminal: `taw` without a prompt opens a conversation (agent.md 5.5).

Each question is its own task with its own contract; earlier questions and answers
ride along as `history`, never earlier tool results, so follow-ups stay cheap.
Steps print live from the event store, and Ctrl+C stops a task at its last
checkpoint so `/resume` can finish it.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from prompt_toolkit.formatted_text import StyleAndTextTuples

from taw_py.chat_actions import AUTONOMY, default_autonomy, list_actions, permissions, review
from taw_py.chat_actions import rollback as undo
from taw_py.chat_input import HINT, make_reader
from taw_py.chat_memory import default_memory, forget, remember, review_memory, show_memory
from taw_py.chat_view import (
    HELP,
    Spinner,
    context_panel,
    paint,
    status_label,
    step_line,
    summary,
    tokens,
    use_color,
)
from taw_py.chat_view import welcome as render_welcome
from taw_py.domain.actions import Autonomy
from taw_py.domain.contract import TaskContract, Turn, make_contract, next_history
from taw_py.domain.events import Event
from taw_py.harness.graph import RunResult, resume_task, run_contract
from taw_py.runtime import Runtime, home_dir

COUNTER_KEYS = ("model_calls", "tool_calls", "input_tokens", "cached_input_tokens", "output_tokens")


@dataclass
class ChatSession:
    runtime: Runtime
    workspace: str | None
    out: TextIO = field(default_factory=lambda: sys.stdout)
    history: tuple[Turn, ...] = ()
    # A task stopped with Ctrl+C, kept with its contract so /resume can finish it.
    pending: tuple[str, TaskContract] | None = None
    totals: dict[str, int] = field(default_factory=lambda: dict.fromkeys(COUNTER_KEYS, 0))
    tasks: int = 0
    # Input tokens of the latest model call: how full the context window is.
    last_input: int = 0
    # Asks the person a question (the approval prompt); the chat loop's own reader.
    read: Callable[[str], str] = input
    # What questions may do to workspace files (agent.md 5.6).
    autonomy: Autonomy = field(default_factory=default_autonomy)
    # Recall approved notes and let the agent propose new ones (agent.md 5.7).
    memory: bool = field(default_factory=default_memory)

    @property
    def color(self) -> bool:
        return use_color(self.out)

    def say(self, text: str, tone: str | None = None) -> None:
        print(paint(text, tone, self.color) if tone else text, file=self.out, flush=True)

    def ask(self, question: str) -> None:
        autonomy: Autonomy = self.autonomy if self.workspace else "observe"
        contract = make_contract(question, workspace_root=self.workspace, history=self.history,
                                 autonomy=autonomy, memory=self.memory)  # fmt: skip
        task_id = str(uuid.uuid4())
        deps, saver = self.runtime.deps, self.runtime.saver
        self._run(task_id, contract, lambda: run_contract(contract, deps, saver, task_id))

    def resume(self) -> None:
        if self.pending is None:
            self.say("没有被打断的任务。", "dim")
            return
        task_id, contract = self.pending
        deps, saver = self.runtime.deps, self.runtime.saver
        self._run(task_id, contract, lambda: resume_task(task_id, deps, saver))

    def _run(self, task_id: str, contract: TaskContract, work: Callable[[], RunResult]) -> None:
        deps, saver, seconds = self.runtime.deps, self.runtime.saver, 0.0

        def again() -> RunResult:
            return resume_task(task_id, deps, saver)

        while True:
            spinner = Spinner()
            result = _watched(self.runtime, task_id, spinner, work, self._observe)
            seconds += spinner.stop()
            self.pending = (task_id, contract)
            if result is None:
                self.say("已打断。进度已保存，输入 /resume 从断点继续。", "amber")
                return
            if result.status != "awaiting_approval":
                break
            if not review(self, task_id):  # stays paused until every change is decided
                self.say("还有修改没决定。输入 /resume 继续审批。", "amber")
                return
            work = again
        self._finish(contract, result, seconds)
        review_memory(self, task_id)

    def _finish(self, contract: TaskContract, result: RunResult, seconds: float) -> None:
        self.pending = None
        self.tasks += 1
        for key in COUNTER_KEYS:
            self.totals[key] += result.counters.get(key, 0)
        if result.status == "completed":
            self.history = next_history(contract, result.answer)
            self.say(f"\n{result.answer}\n")
        else:
            self.say(f"\n{result.error or result.answer}\n", "red")
        self.say(summary(result.status, result.counters, seconds), "dim")

    def _observe(self, event: Event) -> None:
        if event.type == "model.completed":
            self.last_input = int(event.payload.get("usage", {}).get("input_tokens", 0))

    def toolbar(self) -> StyleAndTextTuples:
        """The grey line under the prompt, like TAW's status bar."""
        deps = self.runtime.deps
        place = Path(self.workspace).name if self.workspace else "不使用工作区"
        used = f"{tokens(self.last_input)}/{tokens(deps.model.context_limit_tokens)}"
        facts = (f" {deps.model.model_id} · 工作区 {place} · 上下文 {used}"
                 f" · 前文 {len(self.history)} 轮 · MCP {len(deps.extra_tools)}"
                 f" · {AUTONOMY[self.autonomy]} · 记忆{'开' if self.memory else '关'}")  # fmt: skip
        return [("class:bottom-toolbar.key", facts), ("", f"\n {HINT}")]


def _watched(
    runtime: Runtime,
    task_id: str,
    spinner: Spinner,
    work: Callable[[], RunResult],
    observe: Callable[[Event], None],
) -> RunResult | None:
    """Run `work`, mirroring its events on screen; None when the user pressed Ctrl+C."""

    def show(event: Event) -> None:
        if event.task_id != task_id:
            return
        observe(event)
        line = step_line(event)
        if line:
            spinner.print(line)
        label = status_label(event)
        if label:
            spinner.set(label)

    stop_listening = runtime.deps.store.listen(show)
    spinner.start("正在思考")
    try:
        return work()
    except KeyboardInterrupt:
        return None
    except Exception as error:  # keep the conversation alive; the run itself recorded what it could
        spinner.print(f"✗ 出错：{error}")
        return RunResult(task_id, "failed", "", str(error), {})
    finally:
        stop_listening()


def _new(session: ChatSession, _arg: str) -> None:
    session.history, session.pending = (), None
    session.say("已开始新对话。", "dim")


def _context(session: ChatSession, _arg: str) -> None:
    limit = session.runtime.deps.model.context_limit_tokens
    session.say(context_panel(session.last_input, limit, len(session.history), session.color))


def _switch_workspace(session: ChatSession, arg: str) -> None:
    if arg in {"", "off"}:
        session.workspace = None
        session.say("现在不使用工作区（只靠模型和外部工具回答）。", "dim")
        return
    path = Path(arg).expanduser().resolve()
    if not path.is_dir():
        session.say(f"找不到这个文件夹：{path}", "red")
        return
    session.workspace = str(path)
    session.say(f"工作区：{path}", "dim")


def _status(session: ChatSession) -> None:
    t = session.totals
    session.say(
        f"本次会话：{session.tasks} 个问题 · 对话里记着 {len(session.history)} 轮问答"
        f" · 模型 {t['model_calls']} 次 · 工具 {t['tool_calls']} 次"
        f" · 输入 {tokens(t['input_tokens'])}（缓存 {tokens(t['cached_input_tokens'])}）"
        f" · 输出 {tokens(t['output_tokens'])}",
        "dim",
    )


_COMMANDS: dict[str, Callable[[ChatSession, str], None]] = {
    "/new": _new,
    "/workspace": _switch_workspace,
    "/resume": lambda session, _arg: session.resume(),
    "/status": lambda session, _arg: _status(session),
    "/context": _context,
    "/permissions": permissions,
    "/actions": list_actions,
    "/rollback": undo,
    "/memory": show_memory,
    "/remember": remember,
    "/forget": forget,
    "/help": lambda session, _arg: session.say(HELP),
}


def command(session: ChatSession, line: str) -> bool:
    """Handle a slash command; False means leave the conversation."""
    name, _, arg = line.partition(" ")
    if name in {"/exit", "/quit"}:
        return False
    handler = _COMMANDS.get(name)
    if handler is None:
        session.say(f"没有这个命令：{name}。输入 /help 查看。", "red")
    else:
        handler(session, arg.strip())
    return True


def chat(runtime: Runtime, workspace: str | None, read: Callable[[str], str] | None = None) -> int:
    session = ChatSession(runtime, workspace)
    read = read or make_reader(home_dir(), session.toolbar, lambda: session.workspace)
    session.read = read
    session.say(render_welcome(_facts(runtime, workspace), session.color))
    prompt = "\001\033[38;5;214m\002› \001\033[0m\002" if session.color else "› "
    while True:
        try:
            line = read(prompt).strip()
        except EOFError:
            session.say("")
            return 0
        except KeyboardInterrupt:
            session.say("")
            continue
        if line.startswith("/"):
            if not command(session, line):
                return 0
        elif line:
            session.ask(line)


def _facts(runtime: Runtime, workspace: str | None) -> dict[str, str]:
    deps = runtime.deps
    retrieval = deps.retrieval
    search = "关闭" if retrieval is None else retrieval.mode_label
    return {
        "工作区": workspace or "不使用",
        "模型": deps.model.model_id,
        "检索": search,
        "外部": f"MCP 工具 {len(deps.extra_tools)} 个" if deps.extra_tools else "未配置 MCP",
        "文件权限": AUTONOMY[default_autonomy()] if workspace else "不适用",
        "记忆": "开（/memory 查看）" if default_memory() else "关",
    }
