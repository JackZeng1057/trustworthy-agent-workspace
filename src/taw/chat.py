"""Interactive terminal: `taw` without a prompt opens a conversation (design.md 5.5).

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
from typing import TYPE_CHECKING, TextIO

from taw.chat_actions import autonomy_label, default_autonomy, review
from taw.chat_agents import default_helpers
from taw.chat_chats import record
from taw.chat_commands import command as run_command
from taw.chat_memory import default_memory, review_memory
from taw.chat_models import auto_label
from taw.chat_run import paused_by_provider, watched
from taw.chat_skills import default_citation_check, default_skills, review_skills
from taw.chat_view import (
    Spinner,
    paint,
    summary,
    tokens,
    use_color,
)
from taw.chat_view import welcome as render_welcome
from taw.domain.actions import Autonomy
from taw.domain.attachments import Attachment
from taw.domain.contract import HelpersMode, TaskContract, Turn, make_contract, next_history
from taw.domain.events import Event, tools_called
from taw.domain.skills import Mode
from taw.first_run import missing_part
from taw.harness.carry_on import can_carry_on
from taw.harness.graph import RunResult, resume_task, run_contract
from taw.i18n import t
from taw.runtime import Runtime
from taw.runtime_settings import home_dir

if TYPE_CHECKING:
    from prompt_toolkit.formatted_text import StyleAndTextTuples

COUNTER_KEYS = (
    "model_calls",
    "tool_calls",
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "helper_tokens",
)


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
    # What questions may do to workspace files (design.md 5.6).
    autonomy: Autonomy = field(default_factory=default_autonomy)
    # Recall approved notes and let the agent propose new ones (design.md 5.7).
    memory: bool = field(default_factory=default_memory)
    # The model the person fixed with /model; None lets the router choose (design.md 5.8).
    model: str | None = None
    # Start tasks with the skills that fit and let the agent propose new ones (design.md 5.10).
    skills: bool = field(default_factory=default_skills)
    # Send answers with certainly wrong citations back once (design.md 5.11).
    check_citations: bool = field(default_factory=default_citation_check)
    # Whether questions may send read-only helpers, and who decides (design.md 5.27).
    helpers: HelpersMode = field(default_factory=default_helpers)
    # Files that go with the next question (design.md 5.12).
    files: list[Attachment] = field(default_factory=list)
    # The saved conversation questions go into, shared with the page; and the latest /chats list.
    conversation_id: str | None = None
    listed: list[str] = field(default_factory=list)
    # What ran the latest task, and that task: for the status line and /good, /bad.
    last_model: str | None = None
    last_task: str | None = None
    # Text of the latest model call that was shown while it was generated (design.md 5.9).
    streamed: str = ""

    @property
    def color(self) -> bool:
        return use_color(self.out)

    def say(self, text: str, tone: str | None = None) -> None:
        print(paint(text, tone, self.color) if tone else text, file=self.out, flush=True)

    def ask(self, question: str, mode: Mode = "general") -> None:
        autonomy: Autonomy = self.autonomy if self.workspace else "observe"
        contract = make_contract(
            question,
            workspace_root=self.workspace,
            history=self.history,
            autonomy=autonomy,
            memory=self.memory,
            model=self.model,
            skills=self.skills,
            mode=mode,
            check_citations=self.check_citations,
            attachments=tuple(self.files),
            principal=self.runtime.principal,
            helpers=self.helpers,
        )
        self.files.clear()
        task_id = str(uuid.uuid4())
        record(self, task_id, question)
        deps, saver = self.runtime.deps, self.runtime.saver
        self._run(task_id, contract, lambda: run_contract(contract, deps, saver, task_id))

    def resume(self) -> None:
        if self.pending is None:
            self.say(t("No interrupted task.", "没有被打断的任务。"), "dim")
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
            result = watched(self, task_id, spinner, work)
            seconds += spinner.stop()
            self.pending = (task_id, contract)
            if result is None:
                self.say(
                    t(
                        "Stopped. Progress is saved; type /resume to continue from there.",
                        "已打断。进度已保存，输入 /resume 从断点继续。",
                    ),
                    "amber",
                )
                return
            if result.status != "awaiting_approval":
                break
            if not review(self, task_id):  # stays paused until every change is decided
                self.say(
                    t(
                        "Some changes are still undecided. Type /resume to keep reviewing.",
                        "还有修改没决定。输入 /resume 继续审批。",
                    ),
                    "amber",
                )
                return
            work = again
        if result.status == "failed" and can_carry_on(deps.store, task_id):
            paused_by_provider(self, result, seconds)  # stays pending, for /resume
            return
        self._finish(contract, result, seconds)
        review_memory(self, task_id)
        review_skills(self, task_id)

    def _finish(self, contract: TaskContract, result: RunResult, seconds: float) -> None:
        self.pending, self.last_task = None, result.task_id
        self.tasks += 1
        for key in COUNTER_KEYS:
            self.totals[key] += result.counters.get(key, 0)
        if result.status == "completed":
            called = tools_called(self.runtime.deps.store.events(result.task_id))
            self.history = next_history(contract, result.answer, called)
            shown = self.streamed.strip()  # its end: an answer kept from before was shown too
            if not shown or not result.answer.strip().endswith(shown):
                self.say(f"\n{result.answer}\n")
        else:
            self.say(f"\n{result.error or result.answer}\n", "red")
        self.say(summary(result.status, result.counters, seconds), "dim")

    @property
    def limit(self) -> int:
        """Context window of the model in use (the fixed one, else the latest routed)."""
        fabric = self.runtime.fabric
        name = self.model or self.last_model or fabric.default_model
        known = name if name in fabric.model_ids() else fabric.default_model
        return fabric.adapter(known).context_limit_tokens

    def observe(self, event: Event) -> None:
        if event.type == "model.completed":
            self.last_input = int(event.payload.get("usage", {}).get("input_tokens", 0))
        elif event.type == "model.requested":
            self.last_model = str(event.payload.get("model", ""))

    def toolbar(self) -> StyleAndTextTuples:
        """The grey line under the prompt, like TAW's status bar."""
        deps = self.runtime.deps
        place = Path(self.workspace).name if self.workspace else t("none", "不使用工作区")
        used = f"{tokens(self.last_input)}/{tokens(self.limit)}"
        auto = auto_label()
        name = self.model or (f"{auto}→{self.last_model}" if self.last_model else auto)
        if len(self.runtime.fabric.model_ids()) == 1:
            name = deps.model.model_id
        turns, mcp, level = len(self.history), len(deps.extra_tools), autonomy_label(self.autonomy)
        facts = t(
            f" {name} · workspace {place} · context {used} · earlier {turns} turns"
            f" · MCP {mcp} · {level} · memory {'on' if self.memory else 'off'}",
            f" {name} · 工作区 {place} · 上下文 {used} · 前文 {turns} 轮"
            f" · MCP {mcp} · {level} · 记忆{'开' if self.memory else '关'}",
        )
        if self.files:
            facts += t(f" · attachments {len(self.files)}", f" · 附件 {len(self.files)}")
        from taw.chat_input import hint  # noqa: PLC0415  (the `cli` extra; the reader is open)

        return [("class:bottom-toolbar.key", facts), ("", f"\n {hint()}")]


def _terminal_reader(session: ChatSession) -> Callable[[str], str]:
    """The line editor; an install without the `cli` extra is told how to add it."""
    try:
        from taw.chat_input import make_reader  # noqa: PLC0415  (the `cli` extra)
    except ModuleNotFoundError as error:
        if error.name != "prompt_toolkit":
            raise
        raise SystemExit(missing_part("cli")) from None
    return make_reader(home_dir(), session.toolbar, lambda: session.workspace)


def chat(
    runtime: Runtime,
    workspace: str | None,
    read: Callable[[str], str] | None = None,
    first: str | None = None,
) -> int:
    """The conversation loop; `first` is a slash command run before the first prompt."""
    session = ChatSession(runtime, workspace)
    read = read or _terminal_reader(session)
    session.read = read
    session.say(render_welcome(_facts(runtime, workspace), session.color))
    if first and not run_command(session, first):
        return 0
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
            if not run_command(session, line):
                return 0
        elif line:
            session.ask(line)


def _facts(runtime: Runtime, workspace: str | None) -> dict[str, str]:
    deps = runtime.deps
    retrieval = deps.retrieval
    search = t("off", "关闭") if retrieval is None else retrieval.mode_label
    tools = len(deps.extra_tools)
    return {
        t("Workspace", "工作区"): workspace or t("none", "不使用"),
        t("Models", "模型"): _models(runtime),
        t("Search", "检索"): search,
        t("External", "外部"): (
            t(f"{tools} MCP tools", f"MCP 工具 {tools} 个")
            if tools
            else t("no MCP configured", "未配置 MCP")
        ),
        t("Files", "文件权限"): (
            autonomy_label(default_autonomy()) if workspace else t("n/a", "不适用")
        ),
        t("Memory", "记忆"): (
            t("on (/memory to see)", "开（/memory 查看）") if default_memory() else t("off", "关")
        ),
    }


def _models(runtime: Runtime) -> str:
    names = runtime.fabric.model_ids()
    if len(names) == 1:
        return names[0]
    return t(
        f"{len(names)}, chosen automatically (/model to see or pin)",
        f"{len(names)} 个，自动选择（/model 查看或固定）",
    )
