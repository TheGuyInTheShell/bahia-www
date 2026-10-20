"""Contratos Phase 0-1 del spec 020: manifest, envelope, registry, Decision.

Sin DB, sin red, sin secretos. Cubre T002/T002a/T002b/T003 y T005-T007.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from core.lib.register.addon import Addon, validate_manifest
from core.lib.register import addon_loader
from src.addons.automations.domain.types import validate_envelope
from src.addons.automations.runtime import contracts  # noqa: F401 — el contrato importa sin side effects
from src.addons.automations.runtime import decision, registry
from src.addons.automations.runtime.decision import DecisionRule
from src.addons.automations.runtime.queue import InMemoryExecutionQueue
from src.addons.automations.runtime.recovery import RepositoryRecoverySource


@pytest.fixture(autouse=True)
def _clean_registries():
    registry.clear()
    yield
    registry.clear()


def test_discover_finds_automations_addon() -> None:
    manifests = addon_loader.discover()
    names = [m.name for m in manifests]
    assert "automations" in names
    target = next(m for m in manifests if m.name == "automations")
    assert target.entrypoint == "src.addons.automations.addon"
    valid, errors = addon_loader.validate(manifests)
    assert not errors
    assert target in valid


def test_validate_manifest_rejects_missing_entrypoint() -> None:
    manifest, error = validate_manifest("broken", {"name": "broken", "version": "0.1.0"})
    assert manifest is None
    assert error is not None and "entrypoint" in error.reason


def test_load_addon_returns_contract_instance() -> None:
    manifests = addon_loader.discover()
    target = next(m for m in manifests if m.name == "automations")
    instance = addon_loader.load_addon(target)
    assert isinstance(instance, Addon)
    assert instance.manifest.name == "automations"


def test_envelope_success_and_error_fixtures() -> None:
    ok = validate_envelope({"data": [{"price": 10.5}], "error": None})
    assert ok == {"data": [{"price": 10.5}], "error": None}
    err = validate_envelope({"data": [], "error": "No se pudo transformar la entrada"})
    assert err["error"] == "No se pudo transformar la entrada"


@pytest.mark.parametrize("payload", [[], "oops", None, {"data": []}, {"data": [1], "error": None}, {"data": [], "error": 42}])
def test_envelope_rejects_non_contract_shapes(payload: object) -> None:
    with pytest.raises(ValueError, match="envelope_invalid"):
        validate_envelope(payload)


def test_registry_node_and_trigger_are_typed() -> None:
    class Handler:
        async def execute(self, context, envelope):  # type: ignore[no-untyped-def]
            return {"envelope": envelope, "selected_ports": ["ok"], "error_type": None, "handled": False}

    class Trigger:
        async def normalize(self, event):  # type: ignore[no-untyped-def]
            return {"event_key": "k", "envelope": {"data": [event], "error": None}}

        async def subscribe(self, version):  # type: ignore[no-untyped-def]
            return None

        async def unsubscribe(self, version):  # type: ignore[no-untyped-def]
            return None

    registry.register_node("javascript", Handler())  # type: ignore[arg-type]
    registry.register_trigger("manual", cast(Any, Trigger()))
    assert registry.list_nodes() == ["javascript"]
    assert registry.list_triggers() == ["manual"]
    with pytest.raises(KeyError, match="node_unknown"):
        registry.get_node("nope")


def test_decision_first_match_else_and_skipped() -> None:
    rules: list[DecisionRule] = [
        {"when": "data[0].price > 40", "port": "high"},
        {"when": "data[0].price > 30", "port": "medium"},
    ]
    assert decision.select_port(rules, [{"price": 41.82}]) == "high"
    assert decision.select_port([rules[0]], [{"price": 10}], else_port="fallback") == "fallback"
    assert decision.select_port([rules[0]], [{"price": 10}]) is None  # skipped, no es error
    bad: list[DecisionRule] = [{"when": "price ???", "port": "x"}]
    with pytest.raises(ValueError, match="node_error"):
        decision.select_port(bad, [{"price": 1}])


def test_manifest_declares_addon_owned_sources() -> None:
    target = next(m for m in addon_loader.discover() if m.name == "automations")
    assert target.model_modules == ("src.addons.automations.domain.models",)
    assert target.api_controllers_path == "src/addons/automations/presentation/api"
    assert (
        target.template_controllers_path
        == "src/addons/automations/presentation/pages/automations"
    )
    assert (
        target.partial_controllers_path
        == "src/addons/automations/presentation/partials/automations"
    )


def test_manifest_serves_the_assets_the_panel_references() -> None:
    """El panel carga /automations-static; el manifest debe montar esa ruta."""
    target = next(m for m in addon_loader.discover() if m.name == "automations")

    assert target.static_prefix == "/automations-static"
    assert target.static_path == "src/addons/automations/web/out"


def test_load_addons_registers_instances_without_feature_lifespan() -> None:
    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

    app = FastAPI()
    loaded = addon_loader.load_addons(app, Jinja2Templates(directory="src/app/web"))
    assert [item.manifest.name for item in loaded] == ["automations"]
    assert app.state.addons_by_name["automations"] is loaded[0]
    assert isinstance(loaded[0].recovery_source, RepositoryRecoverySource)
    assert isinstance(loaded[0].recovery_queue, InMemoryExecutionQueue)
    assert app.state.addons_registered is True


def test_replay_fixture_covers_retry_loop_and_merge() -> None:
    fixture = Path("specs/020-automations-addon/replay-fixture.jsonl").read_text(encoding="utf-8").splitlines()
    cases = {json.loads(line)["case"]: json.loads(line) for line in fixture if line.strip()}
    required = {"decision-first-match", "decision-else", "retry-success", "retry-exhausted", "loop-bound", "merge-waiting"}
    assert required <= cases.keys()
    assert cases["retry-success"]["expected"]["attempts"] == 3
    assert cases["retry-exhausted"]["expected"]["status"] == "failed"
    assert cases["loop-bound"]["expected"]["iterations"] == 2
    assert cases["merge-waiting"]["expected"]["input_count"] == 2
    for case in cases.values():
        assert case["mode"] in {"test", "live"}
        assert isinstance(case["trigger"], dict)
        assert isinstance(case["expected"], dict)


def test_replay_fixture_decision_cases() -> None:
    fixture = Path("specs/020-automations-addon/replay-fixture.jsonl").read_text(encoding="utf-8").splitlines()
    cases = {json.loads(line)["case"]: json.loads(line) for line in fixture if line.strip()}
    first = cases["decision-first-match"]
    assert decision.select_port(first["rules"], first["trigger"]["data"]) == first["expected"]["selected_port"]
    other = cases["decision-else"]
    assert (
        decision.select_port(other["rules"], other["trigger"]["data"], else_port=other["else_port"])
        == other["expected"]["selected_port"]
    )
