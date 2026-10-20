"""Nodos custom: manifest `node_modules` y decorador `@automation_node`."""

from __future__ import annotations

import importlib
from typing import Any, cast

import pytest
from fastcore.xml import to_xml
from pydantic import BaseModel

from core.lib.register.addon import AddonManifest, validate_manifest
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime import registry
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.decorator import automation_node
from src.addons.automations.runtime.registry import (
    NodeDefinition,
    get_node,
    get_node_definition,
)
from src.addons.automations.tests.conftest import builtin_modules, register_builtins


@pytest.fixture(autouse=True)
def _clean():
    registry.clear()
    yield
    registry.clear()


class Config(BaseModel):
    value: str = "x"


class Handler:
    async def execute(self, context: NodeContext, envelope: object) -> NodeResult:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# T056 — decorador
# ---------------------------------------------------------------------------


def test_register_node_can_explicitly_replace() -> None:
    first = Handler()
    second = Handler()
    registry.register_node("replaceable", first, NodeDefinition(type="replaceable", version=1, label="A", category="custom"))
    registry.register_node("replaceable", second, NodeDefinition(type="replaceable", version=1, label="B", category="custom"), replace=True)

    assert get_node_definition("replaceable").label == "B"
    assert get_node("replaceable") is second


def test_register_node_rejects_duplicate_by_default() -> None:
    definition = NodeDefinition(type="strict", version=1, label="S", category="custom")
    registry.register_node("strict", Handler(), definition)

    with pytest.raises(ValueError, match="node_duplicate"):
        registry.register_node("strict", Handler(), definition)


def test_builtin_registration_is_idempotent() -> None:
    register_builtins()
    first = get_node_definition("javascript").label
    register_builtins()

    assert get_node_definition("javascript").label == first


# ---------------------------------------------------------------------------
# T056 — decorador
# ---------------------------------------------------------------------------


def test_the_decorator_registers_a_self_contained_class() -> None:
    """Sin argumentos: la clase es la única fuente de su metadata.

    Un kwarg de override sería un segundo sitio donde el tipo y sus puertos
    pueden desincronizarse, que es justo lo que el registro automático evita."""

    @automation_node
    class MyNode(NodeBase):
        type = "my_custom"
        label = "My Custom"
        category = "custom"
        output_ports = ("output", "error")
        config = Config

        async def execute(self, context, envelope):
            raise NotImplementedError

    definition = get_node_definition("my_custom")
    assert definition.label == "My Custom"
    assert definition.category == "custom"
    assert definition.output_ports == ("output", "error")
    assert getattr(MyNode, "__node_definition__") == definition
    # El schema del modelo viaja serializado, y es el mismo que renderiza el
    # formulario: un documento, dos consumidores.
    assert definition.configuration_schema is not None
    assert "value" in cast(dict[str, Any], definition.configuration_schema["properties"])


def test_the_decorator_gives_the_node_its_own_form() -> None:
    @automation_node
    class FormedNode(NodeBase):
        type = "formed"
        label = "Formed"
        config = Config

        async def execute(self, context, envelope):
            raise NotImplementedError

    handler = get_node("formed")
    html = to_xml(cast(NodeBase, handler).config_form_render())
    assert "x-model=\"configValues['value']\"" in html


def test_the_decorator_rejects_a_class_that_is_not_a_node() -> None:
    with pytest.raises(ValueError, match="NodeBase"):

        @automation_node
        class NotANode:
            pass


def test_the_decorator_rejects_a_node_without_execute() -> None:
    with pytest.raises(ValueError, match="execute"):

        @automation_node
        class NoExecute(NodeBase):
            type = "broken"


def test_the_decorator_rejects_an_empty_type() -> None:
    with pytest.raises(ValueError, match="node_invalid"):

        @automation_node
        class Empty(NodeBase):
            type = ""

            async def execute(self, context, envelope):
                raise NotImplementedError


def test_the_decorator_rejects_a_node_with_no_way_out() -> None:
    with pytest.raises(ValueError, match="output port"):

        @automation_node
        class NoPorts(NodeBase):
            type = "no_ports"
            label = "No Ports"
            output_ports = ()

            async def execute(self, context, envelope):
                raise NotImplementedError


def test_the_decorator_rejects_a_duplicate_type() -> None:
    @automation_node
    class First(NodeBase):
        type = "dup"
        label = "First"

        async def execute(self, context, envelope):
            raise NotImplementedError

    with pytest.raises(ValueError, match="node_duplicate"):

        @automation_node
        class Second(NodeBase):
            type = "dup"
            label = "Second"

            async def execute(self, context, envelope):
                raise NotImplementedError


def test_the_decorator_says_which_declaration_is_missing() -> None:
    """Una clase a medio declarar falla diciendo qué falta, no con el
    `AttributeError` de un ClassVar que no existe."""
    with pytest.raises(ValueError, match="label"):

        @automation_node
        class Unlabelled(NodeBase):
            type = "unlabelled"

            async def execute(self, context, envelope):
                raise NotImplementedError


# ---------------------------------------------------------------------------
# T055 — manifest
# ---------------------------------------------------------------------------


def test_manifest_declares_node_modules() -> None:
    resolved, error = validate_manifest(
        "demo",
        {
            "name": "demo",
            "version": "1.0.0",
            "entrypoint": "demo.addon",
            "node_modules": ["demo.nodes", "demo.more_nodes"],
        },
    )

    assert error is None
    assert resolved is not None
    assert resolved.node_modules == ("demo.nodes", "demo.more_nodes")


def test_manifest_defaults_node_modules_to_empty() -> None:
    resolved, _ = validate_manifest(
        "demo", {"name": "demo", "version": "1.0.0", "entrypoint": "demo.addon"}
    )

    assert resolved is not None
    assert resolved.node_modules == ()


def test_manifest_ignores_non_sequence_node_modules() -> None:
    resolved, _ = validate_manifest(
        "demo",
        {
            "name": "demo",
            "version": "1.0.0",
            "entrypoint": "demo.addon",
            "node_modules": "not-a-list",
        },
    )

    assert resolved is not None
    assert resolved.node_modules == ()


def test_automations_manifest_declares_one_module_per_component() -> None:
    """El manifest *es* el catálogo. El loader solo importa lo que hay aquí, y
    cada módulo se registra al importarse, así que un componente que no esté
    en esta tupla no existe para la app."""
    from src.addons.automations.manifest import MANIFEST

    modules = builtin_modules()
    assert len(modules) == 14
    assert "src.addons.automations.nodes.decision" in modules
    assert "src.addons.automations.triggers.cron" in modules
    # `base.py` no registra nada: importarlo no debe contar como componente.
    assert not any(module.endswith(".base") for module in modules)


def test_loader_imports_node_modules_in_declared_order() -> None:
    """El loader solo importa; no registra. Que los 14 componentes aparezcan es
    consecuencia de que cada módulo se registre al importarse, y eso lo prueba
    el test del subproceso de abajo, que sí arranca de cero.

    Lo que este test fija es la otra mitad: que el loader recorre *todos* los
    módulos declarados, sin saltarse ninguno."""
    from core.lib.register.addon_loader import register_node_modules
    from src.addons.automations.manifest import MANIFEST

    resolved, error = validate_manifest("automations", cast("dict[str, Any]", MANIFEST))
    assert error is None
    assert resolved is not None

    assert register_node_modules(resolved) == list(builtin_modules())


def test_every_declared_module_is_importable_and_registers_itself() -> None:
    """El camino del manifest, en un intérprete limpio.

    Importar dentro del proceso del test no demuestra nada: el módulo ya está
    en `sys.modules` y no se reejecuta. Un subproceso sí empieza de cero, que
    es como arranca la app."""
    import subprocess
    import sys

    from src.addons.automations.manifest import MANIFEST

    script = (
        "import importlib\n"
        f"from src.addons.automations.manifest import MANIFEST\n"
        "from src.addons.automations.runtime import registry\n"
        "for module in MANIFEST['node_modules']:\n"
        "    importlib.import_module(module)\n"
        "print(len(registry.list_nodes()), len(registry.list_triggers()))\n"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "10 4", (
        "importing only the manifest must register every component, "
        f"got {result.stdout.strip()!r}"
    )
    assert len(builtin_modules()) == 14


# ---------------------------------------------------------------------------
# T052c — build: una sola ejecución para plugins y addons
# ---------------------------------------------------------------------------


def test_root_rolldown_discovers_plugins_and_addons() -> None:
    from pathlib import Path

    config = Path("rolldown.config.mjs").read_text(encoding="utf-8")
    assert "plugins/**/rolldown.config.mjs" in config
    assert "src/addons/**/rolldown.config.mjs" in config


def test_addon_declares_its_own_workspace_and_build_config() -> None:
    import json
    from pathlib import Path

    root = json.loads(Path("package.json").read_text(encoding="utf-8"))
    assert set(root["workspaces"]) == {"plugins/*", "src/addons/*"}

    addon_package = Path("src/addons/automations/package.json")
    assert addon_package.is_file()
    package = json.loads(addon_package.read_text(encoding="utf-8"))
    assert package["private"] is True
    assert "rolldown" in package["devDependencies"]
    assert Path("src/addons/automations/rolldown.config.mjs").is_file()


def test_addon_build_config_discovers_entries_from_workspace_cwd() -> None:
    """The workspace script loads its config from the addon directory."""
    import subprocess

    result = subprocess.run(  # noqa: S603
        [
            "node",
            "--input-type=module",
            "-e",
            "import config from './rolldown.config.mjs'; "
            "if (Object.keys(config.input ?? {}).length === 0) process.exit(1);",
        ],
        cwd="src/addons/automations",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_tsconfig_typechecks_addon_assets() -> None:
    from pathlib import Path

    tsconfig = Path("tsconfig.json").read_text(encoding="utf-8")
    assert "src/addons/*/presentation/assets/ts/**/*" in tsconfig
