"""Running one task in the terminal: live steps, and the answer as it is written (design.md 5.9).

Steps come from the event store, text from the delta hub. While text is being
written the spinner is paused, so the two never share a line.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from taw.adapters.task_leases import TaskBusy, TaskLeaseLost
from taw.chat_models import routed_line
from taw.chat_view import Spinner, status_label, step_line, summary
from taw.domain.events import Event
from taw.harness.graph import RunResult
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session


class _Screen:
    """What is on screen for the running task: steps, the spinner, streamed text."""

    def __init__(self, session: Session, task_id: str, spinner: Spinner) -> None:
        self.session, self.task_id, self.spinner = session, task_id, spinner
        self.writing = False
        self.helpers: dict[str, str] = {}  # a helper's task id -> its title (design.md 5.27)

    def event(self, event: Event) -> None:
        if event.task_id in self.helpers:  # its steps, under its own name
            line = step_line(event)
            if line:
                self.spinner.print(f"    [{self.helpers[event.task_id]}] {line.strip()}")
            return
        if event.task_id != self.task_id:
            return
        if event.type == "helpers.started":
            self.helpers |= {h["task_id"]: h["title"] for h in event.payload["helpers"]}
            self.spinner.set(t("Helpers are working", "助手们正在做"))
        self.session.observe(event)
        if event.type == "model.requested":
            self.session.streamed = ""
        if event.type == "model.completed" and self.writing:
            self._end_text()
        line = step_line(event) or routed_line(event)
        if line:
            self.spinner.print(line)
        label = status_label(event)
        if label:
            self.spinner.set(label)

    def text(self, task_id: str, piece: str) -> None:
        """A piece of the model's text: print it where the spinner was."""
        if task_id != self.task_id:
            return
        if not self.writing:
            self.spinner.pause()
            self.writing = True
            self.session.out.write("\n")
        self.session.streamed += piece
        self.session.out.write(piece)
        self.session.out.flush()

    def _end_text(self) -> None:
        self.session.out.write("\n\n")
        self.session.out.flush()
        self.writing = False
        self.spinner.resume()

    def close(self) -> None:
        if self.writing:  # cut off mid-sentence (Ctrl+C or a provider error)
            self._end_text()
            self.session.streamed = ""


_BUSY = (
    "This task is running in another TAW (a terminal or the page); continue once it stops.",
    "这个任务正在另一个 TAW（终端或网页）里运行；等它停下再继续。",
)
_LEASE_LOST = (
    "This terminal stopped running the task. Check the task's status before continuing it.",
    "这个终端已停止继续执行。请查看当前任务状态，再决定是否从断点继续。",
)
# The Chinese texts under their old names; `busy_text()` and `lease_lost_text()` follow /lang.
BUSY, LEASE_LOST = _BUSY[1], _LEASE_LOST[1]


def busy_text() -> str:
    return t(*_BUSY)


def lease_lost_text() -> str:
    return t(*_LEASE_LOST)


def paused_by_provider(session: Session, result: RunResult, seconds: float) -> None:
    """The provider could not be used: the task waits for /resume, like one stopped with
    Ctrl+C, and joins the session's totals once it is over (design.md 9.84)."""
    session.say(f"\n{result.error}\n", "red")
    session.say(
        t(
            "Progress is saved; type /resume to continue from there.",
            "进度已保存，输入 /resume 从断点继续。",
        ),
        "amber",
    )
    session.say(summary(result.status, result.counters, seconds), "dim")


def watched(
    session: Session, task_id: str, spinner: Spinner, work: Callable[[], RunResult]
) -> RunResult | None:
    """Run `work`, mirroring it on screen; None when the user pressed Ctrl+C."""
    deps = session.runtime.deps
    screen = _Screen(session, task_id, spinner)
    session.streamed = ""
    stops = [deps.store.listen(screen.event)]
    if deps.deltas:
        stops.append(deps.deltas.listen(screen.text))
    spinner.start(t("Thinking", "正在思考"))
    try:
        return work()
    except KeyboardInterrupt:
        return None
    except TaskLeaseLost:
        spinner.print(f"✗ {lease_lost_text()}")
        return RunResult(task_id, "failed", "", lease_lost_text(), {})
    except TaskBusy:  # the page or another terminal runs it (design.md 9.61)
        spinner.print(f"✗ {busy_text()}")
        return RunResult(task_id, "failed", "", busy_text(), {})
    except Exception as error:  # keep the conversation alive; the run itself recorded what it could
        spinner.print(t(f"✗ Error: {error}", f"✗ 出错：{error}"))
        return RunResult(task_id, "failed", "", str(error), {})
    finally:
        screen.close()
        for stop in stops:
            stop()
