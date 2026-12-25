"""Model profiles, routing and what runs taught us about each model (design.md 5.8).

Ported from TAW's Model Market Router. A task's model is chosen once, at the
start: hard requirements filter the candidates, a rule score ranks them, and
measured results join the score only once a model has enough samples for that
kind of task. The rule-only choice is kept beside the real one (the shadow), so
how much the measurements changed the decision, and what it cost, stay visible.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

ROUTER_VERSION = "adaptive-v1"
SHADOW_VERSION = "rules-v1"
MIN_SAMPLES = 5

Support = Literal["supported", "unknown", "unsupported"]
Location = Literal["local", "cloud"]
TaskCategory = Literal["chat", "workspace_read", "workspace_write"]
ObservationSource = Literal["run", "feedback", "eval"]


class RoutingError(Exception):
    """No model can take the task, or the one asked for is not registered."""


class ModelProfile(BaseModel):
    """What the router knows about a model before any run."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1, max_length=200)
    protocol: str = "openai-compatible"
    location: Location = "cloud"
    context_limit_tokens: int = Field(default=128_000, ge=1)
    tool_calling: Support = "supported"
    # Can read attached images (design.md 5.12); unknown counts as no.
    images: Support = "unsupported"
    # Can read attached PDFs (design.md 5.20); unknown counts as no.
    documents: Support = "unsupported"
    pricing_known: bool = False
    healthy: bool = True
    # The saved provider profile it comes from ("" for the provider in force): models of one
    # provider share its balance, so they run out of credit together (design.md 9.64).
    provider: str = ""


class Requirements(BaseModel):
    """What this task needs of a model, derived from its contract."""

    model_config = ConfigDict(frozen=True)

    tool_calling: bool = False
    images: bool = False
    documents: bool = False
    minimum_context_tokens: int = 0
    location: Location | None = None
    preferred_model: str | None = None


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    accepted: bool
    score: float
    reasons: tuple[str, ...]


class Observation(BaseModel):
    """One finished task, as evidence about the model that ran it."""

    model_config = ConfigDict(frozen=True)

    task_id: str
    model_id: str
    category: TaskCategory
    completed: bool
    # 0..1 from a person's verdict or an eval grade; None when nobody judged it.
    quality: float | None = None
    latency_ms: float = 0
    uncached_input_tokens: int = 0
    failure: str | None = None
    observed_at: float
    source: ObservationSource = "run"


class EvalProfile(BaseModel):
    """A model's measured results for one kind of task."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    category: TaskCategory
    samples: int
    judged: int
    mean_quality: float | None
    completion_rate: float
    p95_latency_ms: float
    mean_uncached_tokens: float
    failure_rate: float
    utility: float


class RouteDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    selected: str
    category: TaskCategory
    router_version: str = ROUTER_VERSION
    # True when measured results changed the choice the rules alone would make.
    adaptive: bool
    shadow_version: str = SHADOW_VERSION
    shadow_model: str
    candidates: tuple[Candidate, ...]
    explanation: str


class ObservationStore(Protocol):
    def record(self, observation: Observation) -> None: ...

    def judge(self, task_id: str, quality: float) -> bool: ...

    def observations(self, category: str | None = None) -> list[Observation]: ...

    def recent(self, category: str | None, limit: int) -> list[Observation]: ...


def category_of(has_workspace: bool, writes: bool) -> TaskCategory:
    """Kinds of task are read off the contract, not guessed from the wording."""
    if not has_workspace:
        return "chat"
    return "workspace_write" if writes else "workspace_read"


def score_profile(profile: ModelProfile, needs: Requirements) -> Candidate:
    """Hard filters first, then TAW's rule score."""
    reasons: list[str] = []
    accepted, score = profile.healthy, 0.0
    if not profile.healthy:
        reasons.append("model is unavailable")
    if needs.tool_calling:
        if profile.tool_calling == "supported":
            score += 20
            reasons.append("tool calling supported")
        else:
            accepted = False
            reasons.append(f"tool calling is {profile.tool_calling}")
    if needs.images and profile.images != "supported":
        accepted = False
        reasons.append("cannot read images")
    if needs.documents and profile.documents != "supported":
        accepted = False
        reasons.append("cannot read documents")
    if needs.location and profile.location != needs.location:
        accepted = False
        reasons.append(f"requires {needs.location} execution")
    if needs.minimum_context_tokens:
        if profile.context_limit_tokens < needs.minimum_context_tokens:
            accepted = False
            reasons.append("context window is too small")
        else:
            score += min(10.0, profile.context_limit_tokens / 100_000)
    if needs.preferred_model == profile.id:
        score += 100
        reasons.append("user preference")
    score += (5 if profile.location == "local" else 0) + (2 if profile.pricing_known else 0)
    score += 3 if profile.healthy else 0
    return Candidate(
        model_id=profile.id,
        accepted=accepted,
        score=score,
        reasons=tuple(reasons or ["healthy baseline model"]),
    )


def _scored(profiles: list[ModelProfile], needs: Requirements) -> list[Candidate]:
    """Sitting out after a failure only steers a task to another model: when every model that
    fits is sitting out (one configured model, say), they are tried anyway, not refused."""
    baseline = [score_profile(_as_asked(profile, needs), needs) for profile in profiles]
    if any(c.accepted for c in baseline) or all(p.healthy for p in profiles):
        return baseline
    retried = [score_profile(p.model_copy(update={"healthy": True}), needs) for p in profiles]
    return [
        c.model_copy(update={"reasons": (*c.reasons, "failed recently; tried as no other fits")})
        if not p.healthy
        else c
        for p, c in zip(profiles, retried, strict=True)
    ]


def _as_asked(profile: ModelProfile, needs: Requirements) -> ModelProfile:
    """A model the person fixed is tried even while it sits out after a failure."""
    asked = profile.id == needs.preferred_model
    return profile.model_copy(update={"healthy": True}) if asked else profile


def _best(candidates: list[Candidate], default_model: str | None) -> Candidate | None:
    """Highest score; on a tie the configured default model, then the name."""
    accepted = [c for c in candidates if c.accepted]
    order = lambda c: (-c.score, c.model_id != default_model, c.model_id)  # noqa: E731
    return min(accepted, key=order) if accepted else None


def route(
    profiles: list[ModelProfile],
    needs: Requirements,
    category: TaskCategory,
    evals: list[EvalProfile],
    default_model: str | None = None,
) -> RouteDecision:
    """Pick a model. Measured utility counts only with enough samples for this category."""
    if not profiles:
        raise RoutingError("No models are registered")
    if needs.preferred_model and all(p.id != needs.preferred_model for p in profiles):
        raise RoutingError(f"Model is not registered: {needs.preferred_model}")
    baseline = _scored(profiles, needs)
    asked = next((c for c in baseline if c.model_id == needs.preferred_model), None)
    if asked and not asked.accepted:  # never swap the person's choice for another model
        raise RoutingError(f"{asked.model_id} cannot take this task: {', '.join(asked.reasons)}")
    shadow = _best(baseline, default_model)
    if shadow is None:
        why = "; ".join(f"{c.model_id}: {', '.join(c.reasons)}" for c in baseline)
        raise RoutingError(f"No compatible model ({why})")
    measured = {e.model_id: e for e in evals if e.category == category and e.samples >= MIN_SAMPLES}
    candidates = [
        candidate.model_copy(
            update={
                "score": candidate.score + measured[candidate.model_id].utility * 50,
                "reasons": (
                    *candidate.reasons,
                    f"measured utility {measured[candidate.model_id].utility:.3f} from "
                    f"{measured[candidate.model_id].samples} runs",
                ),
            }
        )
        if candidate.accepted and candidate.model_id in measured
        else candidate
        for candidate in baseline
    ]
    winner = _best(candidates, default_model) or shadow
    return RouteDecision(
        selected=winner.model_id,
        category=category,
        adaptive=bool(measured) and winner.model_id != shadow.model_id,
        shadow_model=shadow.model_id,
        candidates=tuple(candidates),
        explanation=f"Selected {winner.model_id}: {', '.join(winner.reasons)}",
    )
