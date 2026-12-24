"""Live task feed for the page (design.md 5.9): steps and answer text pushed as they happen.

Server-sent events over one request: each message carries the new steps, the
task's status and the text added to the current model call since the last
message. Text comes from the in-memory hub and is never stored; a page that
connects late gets the current call's text so far, then the rest.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse

from taw.i18n import t
from taw.web.conversation_routes import UUID, latest_check, steps_of
from taw.web.helper_view import HelperWatch
from taw.web.usage_view import UsageWatch

if TYPE_CHECKING:
    from taw.web.runner import TaskRunner

STREAM_TASK = PathParam(pattern=UUID)
WAIT_S = 0.25
KEEPALIVE_S = 15.0
MAX_S = 900.0
HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def feed(runner: TaskRunner, task_id: str, after: int) -> Iterator[str]:
    """Messages until the task stops running (or the time limit; the page then polls)."""
    store, hub = runner.runtime.deps.store, runner.runtime.deps.deltas
    call, sent, first = 0, 0, True
    past = store.events(task_id)
    usage = UsageWatch(runner.runtime.fabric, [e for e in past if e.sequence <= after])
    watch, shown = HelperWatch(store, past), None  # its helpers (5.27)
    started = quiet_since = time.monotonic()
    while True:
        view = runner.view(task_id)  # read first: a finished view never misses steps
        events = store.events(task_id, after)
        after = events[-1].sequence if events else after
        now_call, text = hub.draft(task_id) if hub else (0, "")
        reset = now_call != call
        if reset:
            call, sent = now_call, 0
        piece, sent = text[sent:], len(text)
        running = view is not None and view.status == "running"
        watch.add(events)
        usage.add(events)
        helpers = watch.view(running=running)
        if first or events or piece or reset or not running or helpers != shown:
            task: dict[str, Any] = (
                view.model_dump() if view else {"task_id": task_id, "status": "missing"}
            )
            if view and not running:  # the finished answer's check line (design.md 5.11)
                task["check"] = latest_check(store.events(task_id))
            body: dict[str, Any] = {
                "last": after,
                "steps": steps_of(events),
                "task": task,
                "draft": {"call": call, "reset": reset, "text": piece},
                "helpers": helpers,
                "usage": usage.view(),
            }
            shown = helpers
            yield f"data: {json.dumps(body, ensure_ascii=False)}\n\n"
            first, quiet_since = False, time.monotonic()
        elif time.monotonic() - quiet_since > KEEPALIVE_S:
            yield ": keep-alive\n\n"
            quiet_since = time.monotonic()
        if not running or time.monotonic() - started > MAX_S:
            return
        if hub:
            hub.wait(WAIT_S)
        else:
            time.sleep(WAIT_S)


def mount_stream(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    @app.get("/ui/tasks/{task_id}/stream", dependencies=guarded)
    def stream(task_id: str = STREAM_TASK, after: int = Query(0, ge=0)) -> StreamingResponse:
        if runner.view(task_id) is None:
            raise HTTPException(404, t("Unknown task", "找不到这个任务"))
        return StreamingResponse(
            feed(runner, task_id, after), media_type="text/event-stream", headers=HEADERS
        )
