"""Offline checks for provider profiles, atomic reload rollback, and endpoint probing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from taw.adapters.config import ProviderConfig, load_provider_config
from taw.adapters.provider_file import overlay_path, read_overlay
from taw.adapters.provider_ledger import recent_switches
from taw.adapters.provider_profiles import (
    ProfileError,
    active,
    read_profile,
    save_profile,
    use_profile,
)
from taw.chat_provider import run_provider
from taw.domain.messages import ModelRequest, ModelResponse, ToolCall, Usage
from taw.models.probe import LOOKUP, ORDER, probe_model
from tests_public.scripted import ScriptedModel, answer

SECRET_KEY = "sk-secret-value-never-return-123456"


def _cloud_profile(model: str = "m-a", url: str = "https://a.example/v1") -> dict[str, str]:
    return {
        "TAW_PROVIDER_BASE_URL": url,
        "TAW_MODEL_PROTOCOL": "openai-compatible",
        "TAW_API_KEY": SECRET_KEY,
        "TAW_MODEL": model,
        "TAW_MODELS": model,
    }


def test_profile_validation_ignores_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Host env vars must not let an incomplete profile pass validation and get saved."""
    monkeypatch.setenv("TAW_API_KEY", "sk-env-key-12345678")
    monkeypatch.setenv("TAW_MODEL", "env-model")
    monkeypatch.setenv("TAW_PROVIDER_BASE_URL", "https://env.example/v1")
    with pytest.raises(ProfileError, match="TAW_API_KEY"):
        save_profile(
            "broken",
            {"TAW_PROVIDER_BASE_URL": "https://p.example/v1", "TAW_MODEL": "p-model"},
        )
    with pytest.raises(ProfileError, match="TAW_MODEL"):
        save_profile(
            "no-model",
            {"TAW_PROVIDER_BASE_URL": "https://p.example/v1", "TAW_API_KEY": SECRET_KEY},
        )


def test_active_profile_isolates_shared_config_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While a profile is active, config.env must not leak another provider's fields."""
    shared = tmp_path / "config.env"
    shared.write_text(
        "TAW_PROVIDER_BASE_URL=https://old.example/v1\n"
        "TAW_API_KEY=sk-old-12345678\n"
        "TAW_HARNESS_MODEL=old-harness\n"
        "TAW_MODEL=old-model\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("TAW_CONFIG_PATH", str(shared))
    save_profile("fresh", _cloud_profile("fresh-model", "https://fresh.example/v1"))
    use_profile("fresh")
    loaded = load_provider_config()
    assert loaded.base_url == "https://fresh.example/v1"
    assert loaded.model == "fresh-model"
    assert loaded.api_key == SECRET_KEY


def test_terminal_switch_rolls_back_when_reload_fails() -> None:
    """A failed reload restores provider.env and records no switch in history."""
    save_profile("first", _cloud_profile("model-1", "https://one.example/v1"))
    save_profile("second", _cloud_profile("model-2", "https://two.example/v1"))
    use_profile("first")
    before_bytes = overlay_path().read_bytes()
    messages: list[str] = []

    def fail_reload() -> None:
        raise ValueError("cannot reach local runtime")

    run_provider(lambda text, _tone=None: messages.append(text), "use second", fail_reload)
    assert active() == "first"
    assert overlay_path().read_bytes() == before_bytes
    assert [entry["to"] for entry in recent_switches()] == ["first"]
    assert any("已恢复原配置" in line for line in messages)


def test_web_profile_routes_hide_keys_and_roll_back_on_reload_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient  # noqa: PLC0415  (api extra)

    from taw.api import ApiSettings, create_app  # noqa: PLC0415
    from taw.runtime import open_runtime  # noqa: PLC0415

    save_profile("alpha", _cloud_profile("model-a", "https://alpha.example/v1"))
    save_profile("beta", _cloud_profile("model-b", "https://beta.example/v1"))
    use_profile("alpha")
    rt = open_runtime(tmp_path / "rt_home", model=ScriptedModel([answer("ok")]))
    rt.configured = True
    monkeypatch.setattr(rt, "_reload_models_locked", lambda: (_ for _ in ()).throw(ValueError("x")))
    headers = {"Authorization": "Bearer secret"}
    with TestClient(create_app(rt, ApiSettings(token="secret"))) as client:
        listed = client.get("/ui/config/providers", headers=headers)
        shown = client.get("/ui/config/providers/alpha", headers=headers)
        assert listed.status_code == 200 and shown.status_code == 200
        assert SECRET_KEY not in listed.text and SECRET_KEY not in shown.text
        moved = client.patch(
            "/ui/config/providers/alpha",
            json={"base_url": "https://moved.example/v1"},
            headers=headers,
        )
        assert moved.status_code == 400
        failed_use = client.post("/ui/config/providers/beta/use", headers=headers)
        assert failed_use.status_code == 400
        assert active() == "alpha" and read_overlay().get("TAW_MODEL") == "model-a"
        failed_edit = client.patch(
            "/ui/config/providers/alpha", json={"default_model": "changed"}, headers=headers
        )
        assert failed_edit.status_code == 400
        assert read_profile("alpha")["TAW_MODEL"] == "model-a"
        assert read_overlay().get("TAW_MODEL") == "model-a"


class _ProbedAdapter:
    model_id = "probe-m"
    context_limit_tokens = 128_000

    def __init__(self, responses: list[ModelResponse | Exception]) -> None:
        self._responses = list(responses)

    def generate(self, _request: ModelRequest) -> ModelResponse:
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def test_probe_model_verifies_reply_tools_cache_and_redacts_keys() -> None:
    """probe_model checks reply, usage, tool round-trip, cache hit, and key redaction."""
    cfg = ProviderConfig(
        base_url="https://api.example/v1", api_key=SECRET_KEY, model="probe-m", models=("probe-m",)
    )
    ok_usage = Usage(input_tokens=100, output_tokens=10)
    cached_usage = Usage(input_tokens=3_000, cached_input_tokens=2_400, output_tokens=5)
    tool_calls: tuple[ToolCall, ...] = (
        {"id": "c1", "name": LOOKUP.name, "arguments": {"order_id": ORDER["order_id"]}},
    )
    adapter = _ProbedAdapter(
        [
            ModelResponse(content="TAW-OK", usage=ok_usage),
            ModelResponse(content="", tool_calls=tool_calls, usage=ok_usage),
            ModelResponse(content=f"Order amount is {ORDER['amount']}", usage=ok_usage),
            ModelResponse(content="OK", usage=Usage(input_tokens=3_000, output_tokens=5)),
            ModelResponse(content="OK", usage=cached_usage),
        ]
    )
    report = probe_model(adapter, cfg, sleep=lambda _s: None)
    verdicts = {c.name: c.verdict for c in report.checks}
    assert not report.failed
    assert verdicts["连通与回复"] == "ok" and verdicts["用量返回"] == "ok"
    assert verdicts["工具调用"] == "ok" and verdicts["工具结果回传"] == "ok"
    assert verdicts["提示缓存"] == "ok"

    broken = _ProbedAdapter([RuntimeError(f"auth failed with {SECRET_KEY} and token-abcdef123456")])
    failed = probe_model(broken, cfg, sleep=lambda _s: None)
    assert failed.failed
    dumped = json.dumps([c.detail for c in failed.checks])
    assert SECRET_KEY not in dumped and "token-abcdef123456" not in dumped
