"""Saved conversations for the chat page: list, open, ask, rename, remove (design.md 5.5)."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.adapters.conversations import LIST_LIMIT, title_from
from taw.chat_view import step
from taw.check_view import checked
from taw.domain.actions import Autonomy
from taw.domain.contract import HelpersMode, Turn, make_contract
from taw.domain.events import Event
from taw.domain.skills import Mode
from taw.i18n import t
from taw.web.attachment_routes import AttachmentRef, resolve
from taw.web.helper_view import HelperWatch
from taw.web.identity import Actor, requiring
from taw.web.model_routes import known_model
from taw.web.usage_view import UsageWatch

if TYPE_CHECKING:
    from taw.adapters.conversations import Conversation, ConversationStore
    from taw.web.runner import ApiSettings, TaskRunner

UUID = r"^[0-9a-f-]{36}$"
ID = PathParam(pattern=UUID)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=1, max_length=20_000)
    # Omitted: a new conversation in `workspace`. Given: a follow-up in that one.
    conversation_id: str | None = Field(default=None, pattern=UUID)
    workspace: str | None = None
    # What this question may do to workspace files (design.md 5.6).
    autonomy: Autonomy = "propose"
    # Recall approved notes and let the agent propose new ones (design.md 5.7).
    memory: bool = True
    # A registered model to use; omitted, the router chooses (design.md 5.8).
    model: str | None = Field(default=None, max_length=200)
    # Start with the skills that fit and let the agent propose new ones (design.md 5.10).
    skills: bool = True
    # Send an answer with certainly wrong citations back once (design.md 5.11).
    check_citations: bool = True
    # Files uploaded with POST /attachments (design.md 5.12).
    attachments: list[AttachmentRef] = Field(default=[], max_length=4)
    mode: Mode = "general"
    # Read-only helpers: the model decides, always, or never (design.md 5.27).
    helpers: HelpersMode = "auto"


class RenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)


def steps_of(events: list[Event]) -> list[dict[str, Any]]:
    """What a person sees of a run: tool steps, failures, compaction; with times."""
    shown = []
    for event in events:
        found = step(event)
        if found:
            shown.append({"kind": found[0], "text": found[1], "at": event.at})
    return shown


def _summary(runner: TaskRunner, conversation: Conversation) -> dict[str, Any]:
    last = runner.view(conversation.task_ids[-1], summary=True) if conversation.task_ids else None
    return {
        **conversation.model_dump(exclude={"task_ids"}),
        "turns": len(conversation.task_ids),
        "status": last.status if last else "empty",
        "error": last.error if last else "",  # tells a stop by the person from a failure
    }


def _turn(runner: TaskRunner, task_id: str) -> dict[str, Any]:
    events = runner.runtime.deps.store.events(task_id)
    view = runner.view(task_id)
    contract = events[0].payload.get("contract", {}) if events else {}
    return {
        "question": contract.get("objective", ""),
        "attachments": [
            {"name": a["name"], "kind": a["kind"]} for a in contract.get("attachments", [])
        ],
        "started": events[0].at if events else 0,
        "steps": steps_of(events),
        "last": events[-1].sequence if events else 0,
        "check": latest_check(events),
        "usage": UsageWatch(runner.runtime.fabric, events).view(),
        "helpers": HelperWatch(runner.runtime.deps.store, events).view(
            running=view is not None and view.status == "running"
        ),
        **(view.model_dump() if view else {"task_id": task_id, "status": "missing"}),
    }


def latest_check(events: list[Event]) -> dict[str, str] | None:
    """The latest answer check, for the line under the answer (design.md 5.11)."""
    found = [e for e in events if e.type == "answer.checked"]
    if not found:
        return None
    kind, text = checked(found[-1].payload)
    return {"kind": kind, "text": text}


def _history(runner: TaskRunner, conversation: Conversation) -> tuple[Turn, ...]:
    """Everything up to the newest answered task; a running task must finish first."""
    for task_id in reversed(conversation.task_ids):
        view = runner.view(task_id)
        if view and view.status in {"running", "awaiting_approval"}:
            raise HTTPException(
                409, t("The previous question is still running", "上一个问题还在运行")
            )
        if view and view.status == "completed":
            return runner.history_after(task_id)
    return ()


def mount_conversations(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    store = runner.runtime.conversations

    def found(conversation_id: str) -> Conversation:
        return _found(store, conversation_id)

    @app.get("/ui/conversations", dependencies=guarded)
    def listing(
        limit: int = Query(LIST_LIMIT, ge=1, le=LIST_LIMIT),
        before_updated: float | None = Query(None, ge=0, allow_inf_nan=False),
        before_id: str | None = Query(None, pattern=UUID),
    ) -> list[dict[str, Any]]:
        """For the next page pass the last conversation's updated and id together."""
        if (before_updated is None) != (before_id is None):
            raise HTTPException(422, t("Send both cursor fields", "请同时提供两个分页参数"))
        before = (before_updated, before_id) if before_updated is not None and before_id else None
        return [_summary(runner, c) for c in store.all(limit, before)]

    @app.get("/ui/conversations/{conversation_id}", dependencies=guarded)
    def read(conversation_id: str = ID) -> dict[str, Any]:
        conversation = found(conversation_id)
        return {
            **_summary(runner, conversation),
            "items": [_turn(runner, t) for t in conversation.task_ids],
        }

    # Checking the last turn, starting the task and adding it to the conversation happen
    # together: two follow-ups sent at once would both pass the check and share one history.
    asking = threading.Lock()

    writing = [*guarded, requiring(runner, "task:create", "conversation:write")]

    @app.post("/ui/conversations/ask", status_code=202, dependencies=writing)
    def ask(request: AskRequest, who: Actor) -> dict[str, str]:
        with asking:
            return _ask(runner, settings, request, who)

    _mount_edits(app, store, writing)


def _found(store: ConversationStore, conversation_id: str) -> Conversation:
    conversation = store.get(conversation_id)
    if conversation is None:
        raise HTTPException(404, t("Unknown conversation", "找不到这个对话"))
    return conversation


def _ask(
    runner: TaskRunner, settings: ApiSettings, request: AskRequest, who: str
) -> dict[str, str]:
    store = runner.runtime.conversations
    conversation = _found(store, request.conversation_id) if request.conversation_id else None
    if conversation is not None:
        root = conversation.workspace
        if root:  # the allowed roots may have shrunk since it was started
            settings.workspace(root)
        history = _history(runner, conversation)
    else:
        root = settings.workspace(request.workspace) if request.workspace else None
        history = ()
    # Everything that can refuse the question comes first: a refused first question used to
    # leave an empty conversation in the sidebar (2026-12-01).
    contract = make_contract(
        request.objective,
        workspace_root=root,
        history=history,
        autonomy=request.autonomy,
        memory=request.memory,
        skills=request.skills,
        mode=request.mode,
        check_citations=request.check_citations,
        attachments=resolve(runner.runtime.deps.attachments, request.attachments),
        model=known_model(runner, request.model),
        helpers=request.helpers,
    )
    created = conversation is None
    if conversation is None:
        conversation = store.create(title_from(request.objective), root)
    try:
        task_id = runner.start(contract, who)
    except Exception:
        if created:
            store.delete(conversation.id)
        raise
    store.add_task(conversation.id, task_id)
    return {"conversation_id": conversation.id, "task_id": task_id}


def _mount_edits(app: FastAPI, store: ConversationStore, guarded: list[Any]) -> None:
    @app.patch("/ui/conversations/{conversation_id}", dependencies=guarded)
    def rename(request: RenameRequest, conversation_id: str = ID) -> dict[str, str]:
        if not store.rename(conversation_id, request.title.strip()):
            raise HTTPException(404, t("Unknown conversation", "找不到这个对话"))
        return {"status": "renamed"}

    @app.delete("/ui/conversations/{conversation_id}", dependencies=guarded)
    def remove(conversation_id: str = ID) -> dict[str, str]:
        if not store.delete(conversation_id):
            raise HTTPException(404, t("Unknown conversation", "找不到这个对话"))
        return {"status": "removed"}
