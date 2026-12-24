"""A task's own read-only helpers (design.md 5.27): who decides, what they may do, what it costs."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from taw.chat_agents import agents, default_helpers
from taw.domain.contract import HelpersMode, make_contract, reseal
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness.delegate_step import (
    ASKED,
    HELPER_TOKENS,
    LEFT_TO_YOU,
    MAX_ROUNDS,
    UNDELEGATED_NOTE,
)
from taw.harness.graph import RunResult, run_contract
from taw.runtime import Runtime
from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.delegate_tool import DELEGATE
from taw.web.helper_view import HelperWatch
from tests_public.scripted import ScriptedModel, Step, answer, call, last_tool_result

Make = Callable[[ScriptedModel], Runtime]


class TeamModel(ScriptedModel):
    """One script per speaker: helpers run at the same time, so calls cannot be counted off.
    A helper is known by a word of its task in the first request; the rest is the parent."""

    def __init__(self, parent: list[Step], **helpers: list[Step]) -> None:
        super().__init__(parent)
        self.helpers = {word: ScriptedModel(steps) for word, steps in helpers.items()}

    def generate(self, request: ModelRequest) -> ModelResponse:
        asked = str(next(m for m in request.messages if m["role"] == "user")["content"])
        for word, script in self.helpers.items():
            if f"look at {word}" in asked:
                return script.generate(request)
        return super().generate(request)


def send(*words: str, call_id: str = "d1") -> Step:
    tasks = [{"title": word, "task": f"look at {word}"} for word in words]
    return call(DELEGATE, call_id, tasks=tasks)


def ask(
    rt: Runtime, workspace: Path | None, helpers: HelpersMode = "auto", **more: Any
) -> RunResult:
    root = str(workspace) if workspace else None
    contract = make_contract("compare the notes", workspace_root=root, helpers=helpers, **more)
    return run_contract(contract, rt.deps, rt.saver)


def sent(rt: Runtime, task_id: str) -> list[dict[str, Any]]:
    events = rt.deps.store.events(task_id)
    return [h for e in events if e.type == "helpers.started" for h in e.payload["helpers"]]


def test_the_model_decides_and_reads_the_reports(runtime: Make, workspace: Path) -> None:
    read = call("read_workspace_file", path="notes.md")
    model = TeamModel(
        [send("alpha", "beta"), answer("180 days (notes.md:1)")],
        alpha=[read, answer("alpha found it (notes.md:1)")],
        beta=[answer("beta found nothing")],
    )
    rt = runtime(model)
    result = ask(rt, workspace, check_citations=True)
    assert result.status == "completed" and len(model.requests) == 2
    told = last_tool_result(model.requests[1])
    assert told["reports"] == {"h1": "alpha found it (notes.md:1)", "h2": "beta found nothing"}
    assert {h["status"] for h in told["helpers"].values()} == {"completed"}
    # The parent never opened notes.md itself: its helper's reading backs the citation.
    checked = [e for e in rt.deps.store.events(result.task_id) if e.type == "answer.checked"]
    assert [c["problem"] for c in checked[-1].payload["citations"]] == [None]
    assert result.counters["helper_tokens"] == 315  # three calls of 105, apart from its own
    assert result.counters["input_tokens"] == 200


def test_a_helper_can_only_read_and_cannot_send_more(runtime: Make, workspace: Path) -> None:
    model = TeamModel([send("alpha"), answer("done")], alpha=[send("beta"), answer("could not")])
    rt = runtime(model)
    result = ask(rt, workspace, autonomy="propose", memory=True, skills=True)
    offered = model.helpers["alpha"].offered()
    assert not offered & {DELEGATE, *ACTION_TOOLS, "propose_memory", "propose_skill", "more_tools"}
    assert "not available" in str(model.helpers["alpha"].requests[1].messages[-1]["content"])
    (helper,) = sent(rt, result.task_id)
    contract = rt.deps.store.events(helper["task_id"])[0].payload["contract"]
    assert contract["autonomy"] == "observe" and contract["helpers"] == "off"


def test_off_never_offers_them_and_auto_needs_something_to_read(
    runtime: Make, workspace: Path
) -> None:
    cases: list[tuple[HelpersMode, Path | None, bool]] = [
        ("off", workspace, False),
        ("auto", workspace, True),
        ("auto", None, False),
        ("on", None, True),
    ]
    for mode, root, shown in cases:
        model = TeamModel([answer("hi"), answer("hi")])
        assert ask(runtime(model), root, mode).status == "completed"
        assert (DELEGATE in model.offered()) is shown, (mode, root)
        said = str(model.requests[0].messages[-1]["content"])
        assert (LEFT_TO_YOU in said) is (shown and mode == "auto"), (mode, root)


def test_switched_off_for_everyone_wins(
    runtime: Make, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAW_MULTI_AGENT_ENABLED", "false")
    model = TeamModel([answer("alone")])
    assert ask(runtime(model), workspace, "on").answer == "alone"
    assert DELEGATE not in model.offered()


def test_on_tells_the_model_and_sends_an_answer_without_helpers_back_once(
    runtime: Make, workspace: Path
) -> None:
    model = TeamModel(
        [answer("on my own"), send("alpha"), answer("with help")], alpha=[answer("report")]
    )
    assert ask(runtime(model), workspace, "on").answer == "with help"
    assert ASKED in str(model.requests[0].messages[-1]["content"])
    assert model.requests[1].messages[-1]["content"] == UNDELEGATED_NOTE
    stubborn = TeamModel([answer("on my own"), answer("still alone")])
    assert ask(runtime(stubborn), workspace, "on").answer == "still alone"  # once, not for ever


def test_one_failing_helper_does_not_lose_the_others(runtime: Make, workspace: Path) -> None:
    def broken(_request: ModelRequest) -> ModelResponse:
        raise RuntimeError("provider down")

    model = TeamModel(
        [send("alpha", "beta"), answer("half")], alpha=[broken], beta=[answer("beta report")]
    )
    rt = runtime(model)
    result = ask(rt, workspace)
    told = last_tool_result(model.requests[1])
    assert told["helpers"]["h1"]["status"] == "failed" and "h1" not in told["reports"]
    assert "provider down" in told["helpers"]["h1"]["error"]
    assert result.status == "completed" and told["reports"]["h2"] == "beta report"


def test_rounds_and_tokens_are_limited(runtime: Make, workspace: Path) -> None:
    rounds = [send("alpha", call_id=f"d{i}") for i in range(MAX_ROUNDS + 1)]
    model = TeamModel([*rounds, answer("done")], alpha=[answer("report")] * MAX_ROUNDS)
    rt = runtime(model)
    result = ask(rt, workspace)
    assert len(sent(rt, result.task_id)) == MAX_ROUNDS
    assert "already sent helpers" in str(model.requests[-1].messages[-1]["content"])

    def costly(request: ModelRequest) -> ModelResponse:
        response = answer("dear report")(request)
        usage = response.usage.model_copy(update={"input_tokens": HELPER_TOKENS - 1_000})
        return response.model_copy(update={"usage": usage})

    dear = TeamModel([send("alpha"), send("beta", call_id="d2"), answer("ok")], alpha=[costly])
    ask(runtime(dear), workspace)
    assert "are used up" in str(dear.requests[-1].messages[-1]["content"])


def test_stopping_the_task_stops_its_helpers(runtime: Make, workspace: Path) -> None:
    halt = threading.Event()

    def slow(request: ModelRequest) -> ModelResponse:
        halt.set()  # the person presses stop while the helper is in its first call
        time.sleep(0.2)
        return call("read_workspace_file", path="notes.md")(request)

    model = TeamModel([send("alpha")], alpha=[slow])
    rt = runtime(model)
    deps = replace(rt.deps, stop=lambda: "Stopped by you." if halt.is_set() else "")
    contract = make_contract("compare", workspace_root=str(workspace), helpers="auto")
    result = run_contract(contract, deps, rt.saver)
    assert (result.status, result.error) == ("failed", "Stopped by you.")
    assert len(model.helpers["alpha"].requests) == 1 and len(model.requests) == 1
    assert result.counters["helper_tokens"] == 105  # what it had used still counts


def test_the_page_sees_each_helper(runtime: Make, workspace: Path) -> None:
    read = call("read_workspace_file", path="notes.md")
    model = TeamModel(
        [send("alpha", "beta"), answer("done")], alpha=[read, answer("a")], beta=[answer("b")]
    )
    rt = runtime(model)
    result = ask(rt, workspace)
    events = rt.deps.store.events(result.task_id)
    alpha, beta = HelperWatch(rt.deps.store, events).view(running=False)
    assert (alpha["title"], alpha["status"], alpha["tokens"]) == ("alpha", "completed", 210)
    assert alpha["step"] == "读取 notes.md" and beta["tokens"] == 105
    begun = events[: next(i for i, e in enumerate(events) if e.type == "helpers.started") + 1]
    watch = HelperWatch(rt.deps.store, begun)  # as the live feed: later events come in pieces
    watch.add(events)
    assert [h["status"] for h in watch.view(running=False)] == ["completed", "completed"]


def _settled(client: Any, conversation: str) -> dict[str, Any]:
    for _ in range(100):
        item: dict[str, Any] = client.get(f"/ui/conversations/{conversation}").json()["items"][-1]
        if item["status"] != "running":
            return item
        time.sleep(0.05)
    raise AssertionError("the task did not settle")


def test_the_page_asks_with_helpers_and_can_stop_them(
    runtime: Make, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient  # noqa: PLC0415  (api extra)

    from taw.api import ApiSettings, create_app  # noqa: PLC0415

    begun, go_on = threading.Event(), threading.Event()

    def slow(request: ModelRequest) -> ModelResponse:
        begun.set()
        go_on.wait(10)
        return call("read_workspace_file", path="notes.md")(request)

    model = TeamModel(
        [send("alpha"), answer("done"), send("beta", call_id="d2")],
        alpha=[answer("report")],
        beta=[slow],
    )
    settings = ApiSettings(workspaces=(workspace,))
    with TestClient(create_app(runtime(model), settings)) as client:
        assert client.get("/ui/info").json()["helpers"] is True
        body = {"objective": "compare", "workspace": str(workspace), "helpers": "on"}
        asked = client.post("/ui/conversations/ask", json=body).json()
        item = _settled(client, asked["conversation_id"])
        assert (item["status"], item["answer"]) == ("completed", "done")
        # Its own two calls, 100 tokens each; what the helper used is not mixed in.
        assert item["usage"] == {"context": 100, "limit": 128_000, "input": 200, "cached": 0}
        assert [(h["title"], h["status"]) for h in item["helpers"]] == [("alpha", "completed")]
        report = client.get(f"/tasks/{item['helpers'][0]['task_id']}").json()
        assert report["answer"] == "report"
        assert client.post(f"/tasks/{asked['task_id']}/cancel").status_code == 409  # it is over

        again = client.post("/ui/conversations/ask", json=body).json()
        assert begun.wait(10)
        steps = client.get(f"/ui/tasks/{again['task_id']}/steps").json()
        assert [h["status"] for h in steps["helpers"]] == ["running"]
        assert client.post(f"/tasks/{again['task_id']}/cancel").status_code == 202
        go_on.set()
        item = _settled(client, again["conversation_id"])
        listed = {c["id"]: c for c in client.get("/ui/conversations").json()}
        assert listed[again["conversation_id"]]["error"] == "已按你的要求停止。"
        assert listed[asked["conversation_id"]]["error"] == ""
    assert (item["status"], item["error"]) == ("failed", "已按你的要求停止。")
    assert item["helpers"][0]["status"] == "failed"


def test_the_terminal_switches_who_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    assert default_helpers() == "auto"
    monkeypatch.setenv("TAW_HELPERS", "on")
    assert default_helpers() == "on"
    said: list[str] = []
    service = SimpleNamespace(coordinator=SimpleNamespace(enabled=True))
    session: Any = SimpleNamespace(
        helpers="auto",
        runtime=SimpleNamespace(orchestration=service),
        say=lambda text, *_style: said.append(text),
    )
    agents(session, "off")
    assert session.helpers == "off" and "都不派" in said[-1]
    service.coordinator.enabled = False
    agents(session, "on")
    assert session.helpers == "off" and "TAW_MULTI_AGENT_ENABLED" in said[-1]


def test_contracts_without_helpers_keep_their_old_hash() -> None:
    plain = make_contract("hello")
    assert plain.content_hash == make_contract("hello", helpers="off").content_hash
    asked = make_contract("hello", helpers="on")
    assert asked.content_hash != plain.content_hash
    assert reseal(asked) == asked
