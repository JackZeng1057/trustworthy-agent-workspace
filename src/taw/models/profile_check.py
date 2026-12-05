"""Check one provider profile with real calls, from the page (design.md 5.8, 5.13).

The same checks as `taw probe`, on the profile's default model only (about 10k input
tokens), whether or not the profile is in use. The result is kept beside the profile,
so its card shows when it was last checked and what was found.
"""

from __future__ import annotations

import time
from typing import Any

from taw.adapters.provider_ledger import save_check
from taw.adapters.provider_profiles import ProfileError, checked, read_profile
from taw.cli_probe import where
from taw.i18n import t
from taw.models.probe import ModelReport, Sleep, probe_model
from taw.models.setup import from_config

RANK = {"fail": 3, "warn": 2, "ok": 1}


def check_profile(name: str, sleep: Sleep = time.sleep) -> dict[str, Any]:
    """Run the checks, keep the result, and return it."""
    config = checked(name, read_profile(name))
    try:
        fabric = from_config(config, None)
    except ValueError as error:  # e.g. a local runtime that lists no models
        raise ProfileError(
            t(
                f"Profile {name} cannot connect or list its models: {error}",
                f"档案 {name} 连不上或列不出模型：{error}",
            )
        ) from error
    model = config.model or fabric.default_model
    report = probe_model(fabric.adapter(model), config, sleep)
    result = summarize(report, where(config))
    save_check(name, result)
    return result


def summarize(report: ModelReport, place: str) -> dict[str, Any]:
    worst = max((c.verdict for c in report.checks), key=lambda v: RANK.get(v, 0), default="ok")
    return {
        "at": time.time(),
        "model": report.model,
        "verdict": worst if worst in RANK else "ok",
        "input_tokens": report.input_tokens,
        "where": place,
        "checks": [
            {"name": c.name, "verdict": c.verdict, "detail": c.detail} for c in report.checks
        ],
    }
