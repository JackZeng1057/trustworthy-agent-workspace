"""The model fabric (design.md 5.8): registered models, the routing decision, the evidence.

One provider endpoint may serve several models. The fabric owns their adapters
and profiles, picks one per task, remembers which model failed recently, and
turns finished tasks into observations the next routing decision can use.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from taw.domain.events import Event, ModelAdapter
from taw.domain.model_stats import MAX_OBSERVATIONS, aggregate, regret
from taw.domain.models import (
    EvalProfile,
    ModelProfile,
    Observation,
    ObservationStore,
    Requirements,
    RouteDecision,
    RoutingError,
    TaskCategory,
    route,
    score_profile,
)

COOLDOWN_S = 300.0
# A provider that said it cannot be paid for sits out this long: balances are not topped up
# in minutes, and every task started on it would first fail (design.md 9.64).
CREDIT_COOLDOWN_S = 1800.0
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
        # Where a failed answer is tried again (design.md 9.39); "" when not set.
        self.escalation_model = ""
        # Other saved providers' default models, in the order they take over (9.64).
        self._standby: list[str] = []
        self._no_credit: dict[str, float] = {}  # provider -> until when it sits out

    # -- registry ----------------------------------------------------------------

    @property
    def store(self) -> ObservationStore | None:
        return self._store

    def adapter(self, model_id: str) -> ModelAdapter:
        if model_id not in self._adapters:
            raise RoutingError(f"Model is not registered: {model_id}")
        return self._adapters[model_id]

    def model_ids(self) -> list[str]:
        """The provider in force's models: what a person picks from (standbys are not)."""
        return sorted(m for m in self._adapters if m not in self._standby)

    def knows(self, model_id: str) -> bool:
        """Registered here, standby included: a task moved to one can still be resumed."""
        return model_id in self._adapters

    def profiles(self) -> list[ModelProfile]:
        """Profiles with current health: a model that just failed sits out for a while."""
        now = self._now()
        with self._lock:
            down = {model for model, until in self._unhealthy.items() if until > now}
        return [
            self._profiles[m].model_copy(update={"healthy": m not in down})
            for m in [*self.model_ids(), *self._standby]
        ]

    def mark_failed(self, model_id: str) -> None:
        with self._lock:
            self._unhealthy[model_id] = self._now() + COOLDOWN_S

    # -- other providers when this one cannot be paid for (design.md 9.64) ---------

    def add_standby(self, adapter: ModelAdapter, profile: ModelProfile) -> None:
        """Another saved provider's model: used only while the providers before it cannot pay."""
        if profile.id not in self._adapters:
            self._adapters[profile.id], self._profiles[profile.id] = adapter, profile
            self._standby.append(profile.id)

    def standby(self) -> list[str]:
        return list(self._standby)

    def standby_provider(self, model_id: str) -> str:
        """The saved profile a standby model comes from; '' for the provider in force."""
        return self._profiles[model_id].provider if model_id in self._standby else ""

    def out_of_credit(self, model_id: str) -> None:
        """Its provider refused for want of balance or quota: none of its models is used."""
        with self._lock:
            self._no_credit[self._profiles[model_id].provider] = self._now() + CREDIT_COOLDOWN_S

    def can_pay(self, model_id: str) -> bool:
        with self._lock:
            until = self._no_credit.get(self._profiles[model_id].provider)
        return until is None or until <= self._now()

    def fallback(self, model_id: str, needs: Requirements) -> str | None:
        """The first model of another provider that can still pay and fits the task."""
        failed = self._profiles[model_id].provider
        for candidate in (self.default_model, *self._standby):
            profile = self._profiles[candidate]
            if (
                profile.provider != failed
                and self.can_pay(candidate)
                and score_profile(profile, needs).accepted
            ):
                return candidate
        return None

    def _pool(self, needs: Requirements) -> tuple[list[ModelProfile], str]:
        """The models a task may be routed to: this provider's, or, while it cannot pay, the
        first standby provider that can; the default model of whichever it is."""
        everyone = self.profiles()
        if needs.preferred_model in self._standby:  # the person picked one: it is offered
            return everyone, self.default_model
        own = [p for p in everyone if p.id not in self._standby]
        if any(self.can_pay(p.id) for p in own) or not self._standby:
            return own, self.default_model
        paying = [p for p in everyone if p.id in self._standby and self.can_pay(p.id)]
        return (paying, paying[0].id) if paying else (own, self.default_model)

    # -- routing -----------------------------------------------------------------

    def choose(self, needs: Requirements, category: TaskCategory) -> RouteDecision:
        """Route one task. With no preference, equal scores go to the default model."""
        evals = self.eval_profiles(category)
        pool, default = self._pool(needs)
        return route(pool, needs, category, evals, default)

    # -- evidence ----------------------------------------------------------------

    def eval_profiles(self, category: TaskCategory | None = None) -> list[EvalProfile]:
        if self._store is None:
            return []
        observations, now = self._store.recent(category, MAX_OBSERVATIONS), self._now()
        seen = {(o.model_id, o.category) for o in observations}
        return [aggregate(observations, model, kind, now) for model, kind in sorted(seen)]

    def regrets(self, model_id: str, evals: list[EvalProfile] | None = None) -> dict[str, float]:
        """Per kind of task: utility given up by using `model_id` instead of the best measured."""
        if evals is None:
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
            for e in events
            if e.type == "model.completed"
        )
        counters = last.payload.get("counters", {})
        uncached = counters.get("input_tokens", 0) - counters.get("cached_input_tokens", 0)
        status = str(last.payload.get("status", "failed"))
        self._store.record(
            Observation(
                task_id=last.task_id,
                model_id=model_id,
                category=category,
                completed=status == "completed",
                latency_ms=latency * 1000,
                uncached_input_tokens=max(0, int(uncached)),
                failure=None if status == "completed" else status,
                observed_at=self._now(),
            )
        )

    def judge(self, task_id: str, good: bool) -> bool:
        """A person's verdict on a task's answer becomes its quality score."""
        return self._store.judge(task_id, 1.0 if good else 0.0) if self._store else False


def single(model: ModelAdapter, store: ObservationStore | None = None) -> ModelFabric:
    """A fabric with one model (tests, and a provider configured with one model)."""
    profile = ModelProfile(id=model.model_id, context_limit_tokens=model.context_limit_tokens)
    return ModelFabric({model.model_id: model}, {model.model_id: profile}, model.model_id, store)
