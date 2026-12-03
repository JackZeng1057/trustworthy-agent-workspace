"""An answer that misses its output checks goes back once; missing them again fails the task
with what was missing (design.md 5.11). Scripted here, so the second miss is certain: a real
model told what was missing usually fixes it (design.md 9.72)."""

from __future__ import annotations

from collections.abc import Callable

from taw.domain.checks import OutputChecks
from taw.domain.contract import make_contract
from taw.harness.graph import run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer


def test_a_second_miss_fails_the_task(runtime: Callable[[ScriptedModel], Runtime]) -> None:
    model = ScriptedModel([answer("no summary"), answer("still none")])
    rt = runtime(model)
    contract = make_contract("write something", output_checks=OutputChecks(contains=("SUMMARY",)))
    result = run_contract(contract, rt.deps, rt.saver)
    assert result.status == "failed" and 'does not contain "SUMMARY"' in result.error
    assert 'The final answer must contain "SUMMARY".' in model.requests[0].messages[0]["content"]
    assert "the answer does not contain" in model.requests[1].messages[-1]["content"]
    kinds = [e.type for e in rt.deps.store.events(result.task_id)]
    assert kinds.count("answer.checked") == 2 and kinds[-1] == "run.failed"
