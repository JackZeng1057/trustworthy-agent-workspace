"""Running one task in the terminal: live steps, and the answer as it is written (agent.md 5.9).

Steps come from the event store, text from the delta hub. While text is being
written the spinner is paused, so the two never share a line.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from taw_py.chat_models import routed_line
from taw_py.chat_view import Spinner, status_label, step_line
from taw_py.domain.events import Event
from taw_py.harness.graph import RunResult

if TYPE_CHECKING:
    from taw_py.chat import ChatSession


class _Screen:
    """What is on screen for the running task: steps, the spinner, streamed text."""

    def __init__(self, session: ChatSession, task_id: str, spinner: Spinner) -> None:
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


def watched(
    session: ChatSession, task_id: str, spinner: Spinner, work: Callable[[], RunResult]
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
    except Exception as error:  # keep the conversation alive; the run itself recorded what it could
        spinner.print(f"✗ 出错：{error}")
        return RunResult(task_id, "failed", "", str(error), {})
    finally:
        screen.close()
        for stop in stops:
            stop()
