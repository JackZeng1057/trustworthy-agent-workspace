"""Budget accounting over plain counters, so it lives in checkpointed graph state."""

from __future__ import annotations

from typing import NotRequired, TypedDict

from taw.domain.contract import Budget
from taw.domain.messages import Usage


class Counters(TypedDict):
    model_calls: int
    tool_calls: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    # Uncached input plus output its helpers used (design.md 5.27); absent when it had none.
    helper_tokens: NotRequired[int]


class BudgetExceeded(Exception):
    """The caller's limit, not something the model can work around.

    `counters`: the totals including the call that went over, when it already happened.
    """

    def __init__(self, message: str, counters: Counters | None = None) -> None:
        super().__init__(message)
        self.counters = counters


def empty_counters() -> Counters:
    return {
        "model_calls": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
    }


def uncached(counters: Counters) -> int:
    return max(0, counters["input_tokens"] - counters["cached_input_tokens"])


def spent_total(counters: Counters) -> int:
    """What `max_total_tokens` counts: uncached input plus output, the helpers' included."""
    return uncached(counters) + counters["output_tokens"] + counters.get("helper_tokens", 0)


def total_left(budget: Budget, counters: Counters) -> int | None:
    """Tokens the run may still use under `max_total_tokens`; None when it has no such limit."""
    if budget.execution_mode != "bounded" or budget.max_total_tokens is None:
        return None
    return max(0, budget.max_total_tokens - spent_total(counters))


def before_model_call(budget: Budget, counters: Counters, *, hard: bool = False) -> Counters:
    """Count a model call; in `bounded` mode, or `hard` (an organization's cap applies,
    design.md 5.22.1), refuse it past the limit."""
    nxt: Counters = {**counters, "model_calls": counters["model_calls"] + 1}
    if _counts(budget, hard) and nxt["model_calls"] > budget.max_model_calls:
        raise BudgetExceeded(f"Model call budget exceeded: {nxt['model_calls']}")
    if total_left(budget, counters) == 0:  # nothing left to answer with
        raise BudgetExceeded(f"Total token budget exceeded: {spent_total(counters)}")
    return nxt


def before_tool_call(budget: Budget, counters: Counters, *, hard: bool = False) -> Counters:
    nxt: Counters = {**counters, "tool_calls": counters["tool_calls"] + 1}
    if _counts(budget, hard) and nxt["tool_calls"] > budget.max_tool_calls:
        raise BudgetExceeded(f"Tool call budget exceeded: {nxt['tool_calls']}")
    return nxt


def _counts(budget: Budget, hard: bool) -> bool:
    """Call counts are limits in `bounded` mode. `completion` lets a person's task finish, but
    an organization's cap was only compared with the contract: a task ran 82 model calls under
    a cap of 40 and still completed (2026-12-01)."""
    return hard or budget.execution_mode == "bounded"


def after_model_call(budget: Budget, counters: Counters, usage: Usage) -> Counters:
    """Add provider usage. `completion` limits each call; `bounded` limits the sum."""
    nxt: Counters = {
        **counters,
        "input_tokens": counters["input_tokens"] + usage.input_tokens,
        "cached_input_tokens": counters["cached_input_tokens"] + usage.cached_input_tokens,
        "output_tokens": counters["output_tokens"] + usage.output_tokens,
    }
    spent = uncached(nxt) if budget.execution_mode == "bounded" else usage.uncached_input_tokens
    if spent > budget.max_uncached_input_tokens:
        raise BudgetExceeded(f"Uncached input token budget exceeded: {spent}", nxt)
    over = budget.max_total_tokens is not None and spent_total(nxt) > budget.max_total_tokens
    if budget.execution_mode == "bounded" and over:
        raise BudgetExceeded(f"Total token budget exceeded: {spent_total(nxt)}", nxt)
    return nxt


def input_limit(budget: Budget, counters: Counters) -> int:
    """Uncached input the next call may use."""
    if budget.execution_mode == "completion":
        return budget.max_uncached_input_tokens
    return max(0, budget.max_uncached_input_tokens - uncached(counters))
