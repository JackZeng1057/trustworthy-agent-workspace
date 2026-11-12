"""What a task starts with besides its request: picked skills and project rules (agent.md 5.10).

Both are chosen once, at the start, and recorded as `skill.selected`; a resumed
task keeps the messages it started with.
"""

from __future__ import annotations

from dataclasses import dataclass

from taw_py.domain.contract import TaskContract
from taw_py.domain.skills import MODE_PACK, Selection, render, select
from taw_py.harness.state import RunDeps
from taw_py.skills.builtin import PACKS
from taw_py.skills.project import ProjectRules, project_rules
from taw_py.tools.skill_tools import PROPOSE_SKILL


@dataclass(frozen=True)
class Guidance:
    skills: str = ""
    rules: str = ""
    tools: tuple[str, ...] = ()


def guidance(contract: TaskContract, deps: RunDeps, task_id: str) -> Guidance:
    rules = project_rules(contract.workspace_root)
    selection = _selection(contract, deps)
    if selection.skills or selection.mode != "general" or rules.sources:
        deps.store.append(task_id, "skill.selected", _payload(selection, rules))
    offered = (PROPOSE_SKILL,) if deps.skills and contract.skills else ()
    return Guidance(render(selection), rules.text, offered)


def _selection(contract: TaskContract, deps: RunDeps) -> Selection:
    if deps.skills and contract.skills:
        return deps.skills.select(contract.workspace_root, contract.objective, contract.mode,
                                  contract.principal)  # fmt: skip
    # Skills off: a mode the person chose still brings its own pack, and nothing else.
    pack = MODE_PACK.get(contract.mode)
    own = [skill for p in PACKS if p.id == pack for skill in p.skills]
    return select(own, contract.objective, contract.mode)


def _payload(selection: Selection, rules: ProjectRules) -> dict[str, object]:
    return {
        "mode": selection.mode,
        "skills": [
            {"name": s.name, "source": s.source, "origin": s.origin, "chars": len(s.instructions)}
            for s in selection.skills
        ],
        "shortened": list(selection.shortened),
        "rules": list(rules.sources),
        "rules_chars": len(rules.text),
        "rules_truncated": rules.truncated,
    }
