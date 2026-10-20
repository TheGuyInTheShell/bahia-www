"""Contrato genérico de addons (spec 020, Phase 1).

El núcleo solo aporta el contrato: registro, lifecycle y fuentes de rutas.
Nunca un loader específico por feature (no existe `AutomationLoader`).
El scan de manifests no ejecuta lógica de negocio ni importa entrypoints.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AddonManifest:
    """Manifiesto explícito de un addon instalado."""

    name: str
    version: str
    enabled: bool = True
    entrypoint: str = ""
    route_prefix: str = ""
    menu_extension: str = ""
    model_modules: tuple[str, ...] = ()
    node_modules: tuple[str, ...] = ()
    api_controllers_path: str = ""
    template_controllers_path: str = ""
    partial_controllers_path: str = ""
    static_path: str = ""
    static_prefix: str = ""


@dataclass(frozen=True)
class AddonValidationError:
    manifest: str
    reason: str


def validate_manifest(name: str, data: dict[str, Any]) -> tuple[AddonManifest | None, AddonValidationError | None]:
    """Valida un dict MANIFEST sin importarlo como negocio (puro, sin side effects)."""
    required = ("name", "version", "entrypoint")
    for key in required:
        if not data.get(key):
            return None, AddonValidationError(manifest=name, reason=f"missing required key: {key}")
    models = data.get("model_modules", ())
    node_modules = data.get("node_modules", ())
    route_sources = {
        "api_controllers_path": str(data.get("api_controllers_path", "")),
        "template_controllers_path": str(data.get("template_controllers_path", "")),
        "partial_controllers_path": str(data.get("partial_controllers_path", "")),
        "static_path": str(data.get("static_path", "")),
        "static_prefix": str(data.get("static_prefix", "")),
    }
    return (
        AddonManifest(
            name=str(data["name"]),
            version=str(data["version"]),
            enabled=bool(data.get("enabled", True)),
            entrypoint=str(data["entrypoint"]),
            route_prefix=str(data.get("route_prefix", "")),
            menu_extension=str(data.get("menu_extension", "")),
            model_modules=tuple(models) if isinstance(models, (list, tuple)) else (),
            node_modules=(
                tuple(node_modules) if isinstance(node_modules, (list, tuple)) else ()
            ),
            **route_sources,
        ),
        None,
    )


class Addon:
    """Base de addons: registro y lifecycle sin acoplar la feature al núcleo."""

    manifest: AddonManifest = AddonManifest(name="base", version="0.0.0")
    draining: bool = False

    def register(self, app: Any, template_provider: Any) -> None:
        """Fase Register: expone hooks propios del addon sin depender del núcleo."""

    async def recover(self, app: Any = None) -> None:
        """Fase Recovery: recupera trabajo antes de aceptar nuevos eventos."""

    async def ready(self, app: Any = None) -> None:
        """Fase Ready: inicializa runtime/queue/suscripciones live."""

    async def shutdown(self, app: Any = None) -> None:
        """Fase Shutdown: deja de aceptar eventos y cierra workers."""
        self.draining = True


__all__ = ["Addon", "AddonManifest", "AddonValidationError", "validate_manifest"]
