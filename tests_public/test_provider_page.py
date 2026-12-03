"""The provider page (design.md 5.13): add from the form, cards in order, usage per profile.

Complements test_provider_profiles.py (validation, rollback, probing): here the page's
own routes, the usage each model call records, and what a removed profile leaves.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest

from taw.adapters.provider_ledger import last_check, save_check
from taw.adapters.provider_profiles import active, read_profile
from taw.domain.contract import make_contract
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness.graph import run_contract
from taw.harness.state import model_of
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer

KEY = "sk-page-test-key-never-shown-0001"
HEADERS = {"Authorization": "Bearer t"}


def form(name: str, url: str = "https://relay.example.test/v1", **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "base_url": url,
        "protocol": "openai-compatible",
        "api_key": KEY,
        "models": ["m-1", "m-2"],
        "default_model": "m-1",
        **extra,
    }


@pytest.fixture
def page(runtime: Callable[[ScriptedModel], Runtime]) -> Iterator[tuple[Any, Runtime]]:
    from fastapi.testclient import TestClient  # noqa: PLC0415  (api extra)

    from taw.api import ApiSettings, create_app  # noqa: PLC0415

    rt = runtime(ScriptedModel([answer("ok")]))
    rt.configured = True
    with TestClient(create_app(rt, ApiSettings(token="t"))) as client:
        yield client, rt


def test_a_profile_added_on_the_page_is_stored_and_shown_without_its_key(page: Any) -> None:
    client, _rt = page
    created = client.post("/ui/config/providers", json=form("relay"), headers=HEADERS)
    assert created.status_code == 200, created.text
    assert read_profile("relay")["TAW_API_KEY"] == KEY and KEY not in created.text
    (card,) = created.json()["profiles"]
    assert (card["kind"], card["host"], card["default_model"]) == (
        "third_party",
        "relay.example.test",
        "m-1",
    )
    again = client.post("/ui/config/providers", json=form("relay"), headers=HEADERS)
    assert again.status_code == 400  # never overwrites a profile by accident
    bad = client.post("/ui/config/providers", json=form("Bad Name"), headers=HEADERS)
    assert bad.status_code == 422
    presets = client.get("/ui/config/provider-presets", headers=HEADERS).json()
    assert {"deepseek", "anthropic", "custom"} <= {p["id"] for p in presets}


def test_the_profile_in_use_comes_first_and_cannot_be_removed(page: Any) -> None:
    client, _rt = page
    for name in ("alpha", "zulu"):
        client.post("/ui/config/providers", json=form(name), headers=HEADERS)
    used = client.post("/ui/config/providers/zulu/use", headers=HEADERS).json()
    assert active() == "zulu" and [p["name"] for p in used["profiles"]] == ["zulu", "alpha"]
    assert used["history"][0] | {"at": 0} == {"at": 0, "from": "", "to": "zulu", "via": "web"}
    assert client.delete("/ui/config/providers/zulu", headers=HEADERS).status_code == 400
    save_check("alpha", {"at": 1.0, "verdict": "ok"})
    assert client.delete("/ui/config/providers/alpha", headers=HEADERS).status_code == 200
    assert last_check("alpha") is None  # its check goes with it


def test_each_model_call_counts_toward_the_profile_it_went_through(page: Any) -> None:
    client, rt = page
    client.post("/ui/config/providers", json=form("alpha"), headers=HEADERS)

    def broken(_request: ModelRequest) -> ModelResponse:
        raise RuntimeError("502 Bad Gateway")

    for model in (ScriptedModel([answer("ok")]), ScriptedModel([broken])):
        deps = replace(rt.deps, model=model, fabric=None, provider="alpha")
        run_contract(make_contract("hi"), deps, rt.saver)
    (card,) = client.get("/ui/config/providers", headers=HEADERS).json()["profiles"]
    usage = card["usage"]
    assert usage["calls"] == 1 and usage["failures"] == 1
    assert "502 Bad Gateway" in usage["last_error"] and usage["last_failure"] >= usage["last_ok"]


def test_a_task_already_running_keeps_the_provider_it_began_on(page: Any) -> None:
    client, rt = page
    client.post("/ui/config/providers", json=form("alpha"), headers=HEADERS)
    client.post(
        "/ui/config/providers",
        json=form("beta", "https://other.example.test/v1", models=["b-1"], default_model="b-1"),
        headers=HEADERS,
    )
    client.post("/ui/config/providers/alpha/use", headers=HEADERS)
    running = rt.deps  # what a task started now holds for its whole run
    client.post("/ui/config/providers/beta/use", headers=HEADERS)
    assert running.fabric is not None and running.fabric is not rt.deps.fabric
    assert running.fabric.model_ids() == ["m-1", "m-2"] and running.provider == "alpha"
    assert model_of(running, {"model_id": "m-1"}).model_id == "m-1"  # type: ignore[typeddict-item]
    assert rt.fabric.model_ids() == ["b-1"] and rt.deps.provider == "beta"
