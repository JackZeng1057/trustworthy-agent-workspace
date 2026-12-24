"""A follow-up starts with the tools its conversation used (design.md 9.85).

The tool definitions open every request, so showing one more midway made the provider's
prefix cache miss the rest: a six-question project sent five requests again at full price.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from taw.domain.actions import Autonomy
from taw.domain.contract import Turn, make_contract, next_history, reseal
from taw.domain.events import tools_called
from taw.harness.graph import run_contract
from taw.runtime import Runtime
from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.disclosure import MORE_TOOLS
from tests_public.scripted import ScriptedModel, answer, call

Make = Callable[[ScriptedModel], Runtime]


def _names(model: ScriptedModel, request: int) -> list[str]:
    return [spec.name for spec in model.requests[request].tools]


def _two_questions(make: Make, workspace: Path, autonomy: Autonomy) -> ScriptedModel:
    """The first question unlocks the edit tools and reads; the second only asks."""
    model = ScriptedModel(
        [
            call(MORE_TOOLS, group="edit"),
            call("propose_file_write", "c2", path="a.md", content="x"),
            answer("180 days."),
        ]
    )
    rt = make(model)
    contract = make_contract("Hello", workspace_root=str(workspace), autonomy="propose")
    first = run_contract(contract, rt.deps, rt.saver)
    used = tools_called(rt.deps.store.events(first.task_id))
    follow_up = make_contract(
        "How long is data kept?",
        workspace_root=str(workspace),
        autonomy=autonomy,
        history=next_history(contract, "Proposed.", used),
    )
    run_contract(follow_up, rt.deps, rt.saver)
    return model


def test_a_follow_up_starts_with_what_the_conversation_used(runtime: Make, workspace: Path) -> None:
    model = _two_questions(runtime, workspace, "propose")
    assert not set(ACTION_TOOLS) & set(_names(model, 0))
    assert set(ACTION_TOOLS) <= set(_names(model, -1))


def test_a_read_only_follow_up_keeps_the_short_list(runtime: Make, workspace: Path) -> None:
    model = _two_questions(runtime, workspace, "observe")
    assert not set(ACTION_TOOLS) & set(_names(model, -1))


def test_the_tools_are_sealed_and_turns_without_them_hash_as_before() -> None:
    def follow_up(*tools: str) -> str:
        turn = Turn(question="q1", answer="a1", tools=tools)
        contract = make_contract("q2", history=(turn,))
        assert reseal(contract) == contract
        return contract.content_hash

    assert follow_up() != follow_up("run_tests")
    before = make_contract("q2", history=(Turn(question="q1", answer="a1"),))
    assert follow_up() == before.content_hash
