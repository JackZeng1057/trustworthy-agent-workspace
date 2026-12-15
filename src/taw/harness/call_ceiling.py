"""A ceiling on model calls in `completion` runs (design.md 9.81).

`completion` lets a person's task run to its end, but a model can circle: on 2026-12-10 one
SWE-bench task on qwen-plus made 227 calls (221 workspace searches) in 15 minutes, about
1.6 yuan. Across 669 recorded TAW runs the median was 10 calls and the longest that solved
its task took 61, so the default leaves room for long work and stops the circling.

The call at the ceiling still runs, with a note asking for the answer now, so the person
gets what was found instead of nothing. A call past it ends the run as over budget.
"""

from __future__ import annotations

import os

from taw.domain.contract import Budget

DEFAULT_CEILING = 100
LAST_CALL_NOTE = (
    "[automatic check] This is the last model call this task may make ({calls}). Do not call "
    "any tool. Answer now with what you have found, and say plainly what is left unfinished."
)


def call_ceiling(budget: Budget) -> int | None:
    """The most model calls a run may make on top of its contract; None: no ceiling.

    `bounded` runs keep their own `max_model_calls`. `TAW_MAX_MODEL_CALLS` sets the ceiling
    for `completion` runs; `off` lifts it."""
    if budget.execution_mode != "completion":
        return None
    raw = os.environ.get("TAW_MAX_MODEL_CALLS", "").strip().lower()
    if raw in {"off", "none", "0"}:
        return None
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_CEILING
    return value if value > 0 else DEFAULT_CEILING


def over_ceiling(ceiling: int) -> str:
    return (
        f"Stopped after {ceiling} model calls without a finished answer. "
        "Set TAW_MAX_MODEL_CALLS to allow more, or off to lift the limit."
    )
