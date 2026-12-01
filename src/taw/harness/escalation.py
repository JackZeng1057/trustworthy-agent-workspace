"""Cheap model first, a stronger one only for an answer that failed (design.md 9.39).

Most tasks finish on the default model. When its answer fails a check (an empty
reply, a wrong citation, a failed output check), the one retry runs on
`TAW_ESCALATION_MODEL` instead, so a harder task gets the stronger model without
every task paying for it. The task's routing record keeps the first model, so its
measured results still describe that model.
"""

from __future__ import annotations

from typing import Any

from taw.harness.state import AgentState, RunDeps


def escalate(state: AgentState, deps: RunDeps, reason: str) -> dict[str, Any]:
    """The state change that moves the retry to the stronger model; {} when there is none."""
    fabric = deps.fabric
    stronger = fabric.escalation_model if fabric else ""
    current = state.get("model_id") or ""
    if not fabric or not stronger or stronger == current or stronger not in fabric.model_ids():
        return {}
    deps.store.append(state["task_id"], "model.escalated",
                      {"from": current, "to": stronger, "reason": reason})  # fmt: skip
    return {"model_id": stronger, "escalated_from": current}
