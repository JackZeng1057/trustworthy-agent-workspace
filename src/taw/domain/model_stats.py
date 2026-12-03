"""What the runs measured about a model, folded into one score per kind of task
(design.md 5.8; split from models.py, 2026-12-02)."""

from __future__ import annotations

from taw.domain.models import MIN_SAMPLES, EvalProfile, Observation, TaskCategory

HALF_LIFE_S = 30 * 86_400
MAX_OBSERVATIONS = 500


def _weight(observation: Observation, now: float) -> float:
    return float(2 ** (-max(0.0, now - observation.observed_at) / HALF_LIFE_S))


def _mean(pairs: list[tuple[float, float]]) -> float:
    total = sum(weight for _, weight in pairs)
    return sum(value * weight for value, weight in pairs) / total if total else 0.0


def _percentile(pairs: list[tuple[float, float]], quantile: float) -> float:
    ordered = sorted(pairs)
    target, running = sum(weight for _, weight in ordered) * quantile, 0.0
    for value, weight in ordered:
        running += weight
        if running >= target:
            return value
    return ordered[-1][0] if ordered else 0.0


def aggregate(
    observations: list[Observation], model_id: str, category: TaskCategory, now: float
) -> EvalProfile:
    """Recent runs weigh more (30-day half-life). TAW's utility weights.

    Quality carries 55% when some runs were judged. With none judged, the other
    four parts are rescaled to fill the range, so an unjudged model is ranked by
    completion, tokens, latency and failures alone and never by a made-up score.
    """
    mine = [o for o in observations if o.model_id == model_id and o.category == category]
    items = sorted(mine, key=lambda o: (o.observed_at, o.task_id))[-MAX_OBSERVATIONS:]
    weighted = [(o, _weight(o, now)) for o in items]
    judged = [(o.quality, w) for o, w in weighted if o.quality is not None]
    completion = _mean([(1.0 if o.completed else 0.0, w) for o, w in weighted])
    tokens = _mean([(float(o.uncached_input_tokens), w) for o, w in weighted])
    latency = _percentile([(o.latency_ms, w) for o, w in weighted], 0.95)
    failures = _mean([(0.0 if o.failure is None else 1.0, w) for o, w in weighted])
    rest = (
        0.2 * completion
        + 0.1 / (1 + tokens / 4_000)
        + 0.1 / (1 + latency / 5_000)
        + 0.05 * (1 - failures)
    )
    quality = _mean(judged) if judged else None
    utility = 0.55 * quality + rest if quality is not None else rest / 0.45
    return EvalProfile(
        model_id=model_id,
        category=category,
        samples=len(items),
        judged=len(judged),
        mean_quality=quality,
        completion_rate=completion,
        p95_latency_ms=latency,
        mean_uncached_tokens=tokens,
        failure_rate=failures,
        utility=min(1.0, max(0.0, utility)),
    )


def regret(evals: list[EvalProfile], actual_model: str, category: TaskCategory) -> float | None:
    """How much utility the model in use gives up against the best measured one."""
    measured = {
        e.model_id: e.utility for e in evals if e.category == category and e.samples >= MIN_SAMPLES
    }
    if actual_model not in measured or len(measured) < 2:
        return None
    return max(0.0, max(measured.values()) - measured[actual_model])
