"""Loader genérico de addons y registro de sus fuentes.

El loader descubre manifests, registra modelos y rutas, carga cada addon y
gestiona su lifecycle. No contiene referencias a ninguna feature.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from typing import Any

from loguru import logger

from core.lib.register.addon import (
    Addon,
    AddonManifest,
    AddonValidationError,
    validate_manifest,
)

ADDONS_DIR = Path("src") / "addons"
MANIFEST_FILE = "manifest.py"
MANIFEST_ATTR = "MANIFEST"
_lifecycle_installed = False


def _read_manifest_dict(folder: Path) -> dict[str, Any] | None:
    target = folder / MANIFEST_FILE
    if not target.is_file():
        return None
    module_name = f"_addon_manifest_{folder.name}"
    spec = importlib.util.spec_from_file_location(module_name, target)
    if spec is None or spec.loader is None:
        return None
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 — un manifest roto no bloquea el proceso
        logger.warning(f"[addons] manifest inválido en {folder}: {exc!r}")
        return None
    data = getattr(module, MANIFEST_ATTR, None)
    return data if isinstance(data, dict) else None


def discover(base_dir: Path | None = None) -> list[AddonManifest]:
    """Encuentra manifests válidos y habilitados sin importar entrypoints."""
    base = base_dir or ADDONS_DIR
    if not base.is_dir():
        # Sin esta línea, un CWD equivocado deja la app sin addons y sin error.
        logger.critical(
            f"[addons] no se encontró el directorio de addons: {base.resolve()}. "
            "Los addons no se registran (revisa el directorio de trabajo)."
        )
        return []
    found: list[AddonManifest] = []
    for folder in sorted(base.iterdir()):
        if not folder.is_dir() or folder.name.startswith(("_", ".")):
            continue
        data = _read_manifest_dict(folder)
        if data is None:
            continue
        manifest, _ = validate_manifest(folder.name, data)
        if manifest is not None and manifest.enabled:
            found.append(manifest)
    return found


def validate(manifests: list[AddonManifest]) -> tuple[list[AddonManifest], list[AddonValidationError]]:
    """Verifica contrato mínimo y nombres únicos."""
    seen: set[str] = set()
    valid: list[AddonManifest] = []
    errors: list[AddonValidationError] = []
    for manifest in manifests:
        if manifest.name in seen:
            errors.append(AddonValidationError(manifest=manifest.name, reason="duplicate addon name"))
            continue
        if not manifest.entrypoint:
            errors.append(AddonValidationError(manifest=manifest.name, reason="missing entrypoint"))
            continue
        seen.add(manifest.name)
        valid.append(manifest)
    return valid, errors


def load_addon(manifest: AddonManifest) -> Addon:
    """Importa el entrypoint y devuelve la instancia del addon."""
    module = importlib.import_module(manifest.entrypoint)
    for attr in ("addon", "Addon", "ADDON"):
        candidate = getattr(module, attr, None)
        if isinstance(candidate, Addon):
            return candidate
        if isinstance(candidate, type) and issubclass(candidate, Addon):
            return candidate()
    raise ImportError(
        f"Addon {manifest.name!r}: entrypoint {manifest.entrypoint!r} has no Addon instance"
    )


def register_model_modules(manifest: AddonManifest) -> list[str]:
    """Importa los módulos de modelos declarados para el metadata de Alembic."""
    loaded: list[str] = []
    for module_name in manifest.model_modules:
        try:
            importlib.import_module(module_name)
            loaded.append(module_name)
        except Exception as exc:  # noqa: BLE001 — la app queda degradada y observable
            logger.critical(f"[addons:{manifest.name}] modelo no registrado {module_name}: {exc!r}")
    return loaded


def register_node_modules(manifest: AddonManifest) -> list[str]:
    """Importa los módulos de nodos custom en el orden declarado.

    El orden del manifest fija el de registro: por eso no se escanea el
    directorio. Un módulo roto deja el addon degradado y observable.
    """
    loaded: list[str] = []
    for module_name in manifest.node_modules:
        try:
            importlib.import_module(module_name)
            loaded.append(module_name)
        except Exception as exc:  # noqa: BLE001 — la app queda degradada y observable
            logger.critical(
                f"[addons:{manifest.name}] módulo de nodos no registrado {module_name}: {exc!r}"
            )
    return loaded


def _join_prefix(*parts: str) -> str:
    values = [part.strip("/") for part in parts if part and part.strip("/")]
    return "/" + "/".join(values) if values else ""


def _register_routes(
    app: Any,
    template_provider: Any,
    manifest: AddonManifest,
    api_prefix: str,
    partials_prefix: str,
) -> None:
    """Registra las fuentes de presentación declaradas por un manifest."""
    from core.lib.register.auto_router_api import auto_router_api
    from core.lib.register.auto_router_partials import auto_router_partials
    from core.lib.register.auto_router_templates import auto_router_templates

    route_prefix = _join_prefix(manifest.route_prefix)
    shield_sources = list(getattr(app.state, "addon_shield_sources", []))
    if manifest.api_controllers_path and Path(manifest.api_controllers_path).is_dir():
        shield_sources.append((manifest.api_controllers_path, "API"))
    for path in (manifest.template_controllers_path, manifest.partial_controllers_path):
        if path and Path(path).is_dir():
            shield_sources.append((path, "WEB"))
    app.state.addon_shield_sources = shield_sources
    sources = (
        (
            "api",
            manifest.api_controllers_path,
            lambda path: auto_router_api(
                app=app,
                controllers_path=path,
                prefix=_join_prefix(api_prefix, route_prefix),
            ),
        ),
        (
            "templates",
            manifest.template_controllers_path,
            lambda path: auto_router_templates(
                app=app,
                template_provider=template_provider,
                templates_controllers_path=path,
                prefix=route_prefix,
                statics_prefix=manifest.static_prefix,
                statics_path=manifest.static_path,
            ),
        ),
        (
            "partials",
            manifest.partial_controllers_path,
            lambda path: auto_router_partials(
                app=app,
                template_provider=template_provider,
                partials_controllers_path=path,
                prefix=_join_prefix(partials_prefix, route_prefix),
            ),
        ),
    )
    for source_name, path, register in sources:
        if not path:
            continue
        if not Path(path).is_dir():
            logger.debug(f"[addons:{manifest.name}] fuente {source_name} aún no existe: {path}")
            continue
        try:
            register(path)
        except Exception as exc:  # noqa: BLE001 — una fuente rota no oculta las demás
            logger.critical(f"[addons:{manifest.name}] registro {source_name} falló: {exc!r}")


def _install_lifecycle_hooks() -> None:
    global _lifecycle_installed
    if _lifecycle_installed:
        return

    from core.lib.hooks.lifespan import on_app_ready, on_app_shutdown

    @on_app_ready
    async def _ready_loaded_addons(app: Any) -> None:
        await ready_addons(app)

    @on_app_shutdown
    async def _shutdown_loaded_addons(app: Any) -> None:
        await shutdown_addons(app)

    _lifecycle_installed = True


async def ready_addons(app: Any) -> None:
    """Arranca todos los addons registrados, sin halting de la app."""
    if app is None:
        return
    instances = list(getattr(app.state, "addons", []))
    completed = set(getattr(app.state, "addons_ready", set()))
    for instance in instances:
        name = instance.manifest.name
        if name in completed:
            continue
        instance.draining = False
        # Recovery y ready se aíslan: sin esquema (migraciones sin aplicar) el
        # addon sigue operando, solo pierde la recuperación de ejecuciones.
        try:
            await instance.recover(app)
        except Exception as exc:  # noqa: BLE001 — recovery no bloquea el arranque
            logger.critical(f"[addons:{name}] recovery falló (degradado): {exc!r}")
        try:
            await instance.ready(app)
        except Exception as exc:  # noqa: BLE001 — un addon opcional queda degradado
            logger.critical(f"[addons:{name}] ready falló (degradado): {exc!r}")
        else:
            completed.add(name)
            logger.info(f"[addons:{name}] ready (v{instance.manifest.version})")
    app.state.addons_ready = completed


async def shutdown_addons(app: Any) -> None:
    """Cierra todos los addons en orden inverso, sin halting del cierre."""
    if app is None:
        return
    instances = list(getattr(app.state, "addons", []))
    stopped = set(getattr(app.state, "addons_stopped", set()))
    for instance in reversed(instances):
        name = instance.manifest.name
        if name in stopped:
            continue
        try:
            await instance.shutdown(app)
        except Exception as exc:  # noqa: BLE001 — shutdown nunca tumba el proceso
            logger.critical(f"[addons:{name}] shutdown falló: {exc!r}")
        else:
            stopped.add(name)
            logger.info(f"[addons:{name}] shutdown (draining)")
    app.state.addons_stopped = stopped


def load_addons(
    app: Any,
    template_provider: Any,
    api_prefix: str = "/api/v1",
    partials_prefix: str = "/partials",
    base_dir: Path | None = None,
) -> list[Addon]:
    """Descubre, registra y deja listos para el lifecycle todos los addons."""
    if getattr(app.state, "addons_registered", False):
        return list(getattr(app.state, "addons", []))

    manifests = discover(base_dir)
    valid, errors = validate(manifests)
    for error in errors:
        logger.warning(f"[addons] manifest ignorado {error.manifest}: {error.reason}")
    logger.info(
        f"[addons] {len(valid)} addon(s) válidos: "
        f"{[item.name for item in valid] or 'ninguno'}"
    )

    loaded: list[Addon] = []
    for manifest in valid:
        try:
            register_model_modules(manifest)
            register_node_modules(manifest)
            instance = load_addon(manifest)
            _register_routes(app, template_provider, manifest, api_prefix, partials_prefix)
            instance.register(app, template_provider)
        except Exception as exc:  # noqa: BLE001 — continuar con los demás addons
            logger.critical(f"[addons:{manifest.name}] registro falló (degradado): {exc!r}")
        else:
            loaded.append(instance)

    app.state.addons = loaded
    app.state.addons_by_name = {instance.manifest.name: instance for instance in loaded}
    app.state.addons_registered = True
    _install_lifecycle_hooks()
    return loaded


__all__ = [
    "ADDONS_DIR",
    "discover",
    "load_addon",
    "load_addons",
    "ready_addons",
    "register_model_modules",
    "register_node_modules",
    "shutdown_addons",
    "validate",
]
