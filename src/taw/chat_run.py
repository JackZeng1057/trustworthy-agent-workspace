"""Running one task in the terminal: live steps, and the answer as it is written (design.md 5.9).

Steps come from the event store, text from the delta hub. While text is being
written the spinner is paused, so the two never share a line.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from taw.adapters.task_leases import TaskBusy, TaskLeaseLost
from taw.chat_models import routed_line
from taw.chat_view import Spinner, status_label, step_line
from taw.domain.events import Event
from taw.harness.graph import RunResult

if TYPE_CHECKING:
    from taw.chat_session import Session


class _Screen:
    """What is on screen for the running task: steps, the spinner, streamed text."""

    def __init__(self, session: Session, task_id: str, spinner: Spinner) -> None:
        self.session, self.task_id, self.spinner = session, task_id, spinner
        self.writing = False

    def event(self, event: Event) -> None:
        if event.task_id != self.task_id:
            return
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


BUSY = "这个任务正在另一个 TAW（终端或网页）里运行；等它停下再继续。"
LEASE_LOST = "这个终端已停止继续执行。请查看当前任务状态，再决定是否从断点继续。"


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
    spinner.start("正在思考")
    try:
        return work()
    except KeyboardInterrupt:
        return None
    except TaskLeaseLost:
        spinner.print(f"✗ {LEASE_LOST}")
        return RunResult(task_id, "failed", "", LEASE_LOST, {})
    except TaskBusy:  # the page or another terminal runs it (design.md 9.61)
        spinner.print(f"✗ {BUSY}")
        return RunResult(task_id, "failed", "", BUSY, {})
    except Exception as error:  # keep the conversation alive; the run itself recorded what it could
        spinner.print(f"✗ 出错：{error}")
        return RunResult(task_id, "failed", "", str(error), {})
    finally:
        screen.close()
        for stop in stops:
            stop()
