"""The model fabric (agent.md 5.8): registered models, the routing decision, the evidence.

One provider endpoint may serve several models. The fabric owns their adapters
and profiles, picks one per task, remembers which model failed recently, and
turns finished tasks into observations the next routing decision can use.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from taw.domain.events import Event, ModelAdapter
from taw.domain.models import (
    EvalProfile,
    ModelProfile,
    Observation,
    ObservationStore,
    Requirements,
    RouteDecision,
    RoutingError,
    TaskCategory,
    aggregate,
    regret,
    route,
)

COOLDOWN_S = 300.0
CATEGORIES: tuple[TaskCategory, ...] = ("chat", "workspace_read", "workspace_write")


class ModelFabric:
    def __init__(
        self,
        adapters: dict[str, ModelAdapter],
        profiles: dict[str, ModelProfile],
        default_model: str,
        store: ObservationStore | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        if default_model not in adapters or set(adapters) != set(profiles):
            raise ValueError("Every model needs an adapter and a profile; the default must be one")
        self._adapters, self._profiles = adapters, profiles
        self.default_model, self._store, self._now = default_model, store, now
        self._unhealthy: dict[str, float] = {}
        self._lock = threading.Lock()
        # Where a failed answer is tried again (agent.md 9.39); "" when not set.
        self.escalation_model = ""

    # -- registry ----------------------------------------------------------------

    @property
    def store(self) -> ObservationStore | None:
        return self._store

    def adopt(self, other: ModelFabric) -> None:
        """Take `other`'s models in place (settings changed on the page); tasks already
        running keep the adapter they were routed to."""
        with self._lock:
            self._adapters, self._profiles = dict(other._adapters), dict(other._profiles)
            self.default_model = other.default_model
            self.escalation_model = other.escalation_model
            self._unhealthy.clear()

    def adapter(self, model_id: str) -> ModelAdapter:
        if model_id not in self._adapters:
            raise RoutingError(f"Model is not registered: {model_id}")
        return self._adapters[model_id]

    def model_ids(self) -> list[str]:
        return sorted(self._adapters)

    def profiles(self) -> list[ModelProfile]:
        """Profiles with current health: a model that just failed sits out for a while."""
        now = self._now()
        with self._lock:
            down = {model for model, until in self._unhealthy.items() if until > now}
        return [self._profiles[m].model_copy(update={"healthy": m not in down})
                for m in self.model_ids()]  # fmt: skip

    def mark_failed(self, model_id: str) -> None:
        with self._lock:
            self._unhealthy[model_id] = self._now() + COOLDOWN_S

    # -- routing -----------------------------------------------------------------

    def choose(self, needs: Requirements, category: TaskCategory) -> RouteDecision:
        """Route one task. With no preference, equal scores go to the default model."""
        evals = self.eval_profiles(category)
        return route(self.profiles(), needs, category, evals, self.default_model)

    # -- evidence ----------------------------------------------------------------

    def eval_profiles(self, category: TaskCategory | None = None) -> list[EvalProfile]:
        if self._store is None:
            return []
        observations, now = self._store.observations(category), self._now()
        seen = {(o.model_id, o.category) for o in observations}
        return [aggregate(observations, model, kind, now) for model, kind in sorted(seen)]

    def regrets(self, model_id: str) -> dict[str, float]:
        """Per kind of task: utility given up by using `model_id` instead of the best measured."""
        evals = self.eval_profiles()
        found: dict[str, float] = {}
        for category in CATEGORIES:
            value = regret(evals, model_id, category)
            if value is not None:
                found[category] = round(value, 4)
        return found

    def observe(self, events: list[Event], model_id: str, category: TaskCategory) -> None:
        """Record a finished task: did it complete, how long the model took, what it cost."""
        if self._store is None or not events:
            return
        last = events[-1]
        requested = {e.payload.get("call"): e.at for e in events if e.type == "model.requested"}
        latency = sum(
            max(0.0, e.at - requested.get(e.payload.get("call"), e.at))
            for e in events if e.type == "model.completed"
        )  # fmt: skip
        counters = last.payload.get("counters", {})
        uncached = counters.get("input_tokens", 0) - counters.get("cached_input_tokens", 0)
        status = str(last.payload.get("status", "failed"))
        self._store.record(Observation(
            task_id=last.task_id, model_id=model_id, category=category,
            completed=status == "completed", latency_ms=latency * 1000,
            uncached_input_tokens=max(0, int(uncached)),
            failure=None if status == "completed" else status, observed_at=self._now(),
        ))  # fmt: skip

    def judge(self, task_id: str, good: bool) -> bool:
        """A person's verdict on a task's answer becomes its quality score."""
        return self._store.judge(task_id, 1.0 if good else 0.0) if self._store else False


def single(model: ModelAdapter, store: ObservationStore | None = None) -> ModelFabric:
    """A fabric with one model (tests, and a provider configured with one model)."""
    profile = ModelProfile(id=model.model_id, context_limit_tokens=model.context_limit_tokens)
    return ModelFabric({model.model_id: model}, {model.model_id: profile}, model.model_id, store)
