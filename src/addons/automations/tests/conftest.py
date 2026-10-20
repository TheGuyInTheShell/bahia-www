"""Fixtures del addon automations.

El catálogo de componentes vive en el manifiesto correspondiente y aquí se
importa desde ahí. Repetir listas en los tests las convertiría en catálogos
paralelos que se quedan viejos en silencio.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable
from typing import cast

import pytest

from src.addons.automations.runtime.registry import (
    TriggerDefinition,
    register_node,
    register_trigger,
)


def builtin_modules() -> tuple[str, ...]:
    from src.addons.automations.manifest import MANIFEST

    return tuple(cast(Iterable[str], MANIFEST["node_modules"]))


def _register_modules(modules: tuple[str, ...]) -> None:
    """Reinscribe módulos ya importados después de limpiar el registry.

    Importar no basta: `importlib.import_module` no reejecuta un módulo que ya
    está en `sys.modules`, así que tras el `registry.clear()` de otro test hay
    que reinscribir la singleton que cada módulo exporta. El manifest sigue
    siendo la única lista; esto solo la lee.
    """
    for module in modules:
        imported = importlib.import_module(module)
        components = getattr(imported, "NODES", None) or getattr(imported, "TRIGGERS", None)
        if components is None:
            component = getattr(imported, "NODE", None) or getattr(imported, "TRIGGER", None)
            components = (component,) if component is not None else ()
        for component in components:
            definition = component.definition()
            if isinstance(definition, TriggerDefinition):
                register_trigger(definition.type, component, definition)
            else:
                register_node(definition.type, component, definition, replace=True)



def register_builtins() -> None:
    """Registra únicamente los componentes genéricos del addon."""
    _register_modules(builtin_modules())


@pytest.fixture
def components() -> None:
    register_builtins()
