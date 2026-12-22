"""`Session`: what slash commands need of a terminal chat session (breaks chat <-> chat_* cycles).

The concrete class is `taw.chat.ChatSession`; mypy checks it still fits.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, TextIO

from taw.domain.actions import Autonomy
from taw.domain.attachments import Attachment
from taw.domain.contract import HelpersMode, TaskContract, Turn
from taw.domain.events import Event
from taw.domain.skills import Mode
from taw.runtime import Runtime


class Session(Protocol):
    runtime: Runtime
    workspace: str | None
    out: TextIO
    history: tuple[Turn, ...]
    pending: tuple[str, TaskContract] | None
    totals: dict[str, int]
    tasks: int
    last_input: int
    autonomy: Autonomy
    memory: bool
    model: str | None
    skills: bool
    check_citations: bool
    helpers: HelpersMode
    files: list[Attachment]
    conversation_id: str | None
    listed: list[str]
    last_model: str | None
    last_task: str | None
    streamed: str

    @property
    def read(self) -> Callable[[str], str]: ...

    @property
    def color(self) -> bool: ...

    @property
    def limit(self) -> int: ...

    def say(self, text: str, tone: str | None = None) -> None: ...

    def ask(self, question: str, mode: Mode = "general") -> None: ...

    def resume(self) -> None: ...

    def observe(self, event: Event) -> None: ...
