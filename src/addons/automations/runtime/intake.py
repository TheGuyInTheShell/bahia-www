"""El camino que faltaba: un evento externo que arranca una ejecución live.

Hasta ahora el addon sabía ejecutar un grafo (`runtime/walk.py`) y guardar sus
trazas (`runtime/handler.py`), pero nada convertía un evento de fuera en una
fila `queued`: los triggers se registraban, se servían en la palette y se
validaban al compilar, y ahí se acababa. `walk_graph` ni siquiera los invoca
—los trata como nodos de paso (`runtime/walk.py:92-99`).

Este módulo es el puente, y es genérico a propósito: indexa las automatizaciones
live por tipo de trigger y entrega el evento a las que le corresponde. Los
conectores publican sus eventos a través de este contrato sin que el addon tenga
que conocer sus tipos concretos.

El índice es caché derivada de una tabla, y se reconstruye entero. Mantenerlo con
`enable_live`/`disable_live`/`publish`/`rollback` serían cuatro métodos que
actualizar y un cuarto que se olviden; un `refresh()` no se olvida de nada. Lo
que cuesta es hasta un intervalo de retardo entre activar live y que el trigger
arme —gratis frente a un gestor de 15 min— y la compensación es llamar
`refresh()` desde `enable_live` si alguna vez molesta.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TypedDict, cast

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import SessionAsync
from core.lib.register.container import resolve
from src.addons.automations.domain.repository import (
    AutomationRepository,
    AutomationVersionRepository,
)
from src.addons.automations.domain.services import IdempotencyService
from src.addons.automations.domain.secrets import restore_definition
from src.addons.automations.domain.types import JsonObject
from src.addons.automations.runtime import envelope_cache
from src.addons.automations.runtime.contracts import PublishedVersion
from src.addons.automations.runtime.dispatcher import get_dispatcher
from src.addons.automations.runtime.registry import (
    get_trigger,
    validate_trigger_config,
)

from .graph import AutomationGraph


@dataclass(frozen=True)
class Subscription:
    """Una automatización live y el nodo trigger que la dispara."""

    automation_id: int
    owner_id: int
    version_id: int
    node_id: str
    type: str
    config: dict[str, object]

    @property
    def key(self) -> str:
        """La identidad del disparador para el estado de edge y el cooldown.

        Sin `owner_id` porque la suscripción ya pertenece a un usuario y un
        mismo par (automation, nodo) no puede repetirse.
        """
        return f"{self.automation_id}:{self.node_id}"


_INDEX: dict[str, list[Subscription]] = {}
_CRON_SCHEDULES: dict[str, PublishedVersion] = {}


class _TriggerNode(TypedDict):
    """Un nodo trigger de una definición publicada, ya normalizado.

    Un `dict[str, object]` a pelo hacía que `node["type"]` fuera `object` y que
    las cuatro líneas de armado fallaran el chequeo de tipos. Nombrar las tres
    claves cuesta lo mismo y deja el campo en `str`.
    """

    id: str
    type: str
    config: dict[str, object]


def subscriptions_for(trigger_type: str, owner_id: int) -> list[Subscription]:
    return [sub for sub in _INDEX.get(trigger_type, ()) if sub.owner_id == owner_id]


def indexed_count(trigger_type: str | None = None) -> int:
    if trigger_type is None:
        return sum(len(subs) for subs in _INDEX.values())
    return len(_INDEX.get(trigger_type, ()))


@contextlib.asynccontextmanager
async def _session() -> AsyncIterator[AsyncSession]:
    """Una sesión por operación: esto corre en una task, sin request."""
    session = SessionAsync()
    try:
        yield session
    finally:
        await session.rollback()
        await session.close()


async def refresh() -> int:
    """Reconstruye el índice desde `automations` donde live está habilitado.

    Devuelve cuántas suscripciones hay. Nunca lanza: el arranque no puede caer
    porque la base todavía no responda (`addon.py` ya tiene su propio guard para
    eso) y un índice vacío solo retrasa un disparo.
    """
    global _INDEX, _CRON_SCHEDULES
    index: dict[str, list[Subscription]] = {}
    cron_schedules: dict[str, PublishedVersion] = {}
    try:
        async with _session() as session:
            automations = resolve(AutomationRepository)
            versions = resolve(AutomationVersionRepository)
            live = await automations.list_live(db=session)
            for automation in live:
                # La fila se carga por este id, así que el id ES la versión:
                # `AutomationVersionRead` no expone su primaria a propósito.
                version_id = automation.published_version_id
                if version_id is None:
                    continue
                version = await versions.get_by_id(version_id, db=session)
                if version is None:
                    continue
                for node in _trigger_nodes(version.definition_json):
                    index.setdefault(node["type"], []).append(
                        Subscription(
                            automation_id=automation.id,
                            owner_id=automation.owner_id,
                            version_id=version_id,
                            node_id=node["id"],
                            type=node["type"],
                            config=node["config"],
                        )
                    )
                    if node["type"] == "cron":
                        schedule_key = (
                            f"{automation.id}:{version_id}:{node['id']}"
                        )
                        cron_schedules[schedule_key] = {
                            "automation_id": str(automation.id),
                            "version_id": str(version_id),
                            "revision": version.revision,
                            "owner_id": automation.owner_id,
                            "config": cast(JsonObject, node["config"]),
                            "node_id": node["id"],
                        }
        cron_available = await _reconcile_cron_schedules(cron_schedules)
    except Exception as exc:  # noqa: BLE001 — the index is a cache, not a requirement
        logger.error(f"automations intake: no se pudo reconstruir el índice: {exc!r}")
        await _unsubscribe_cron_schedules({**_CRON_SCHEDULES, **cron_schedules})
        _CRON_SCHEDULES = {}
        _INDEX = {}
        return 0

    _INDEX = index
    _CRON_SCHEDULES = cron_schedules if cron_available else {}
    return indexed_count()


def clear() -> None:
    global _INDEX, _CRON_SCHEDULES
    _INDEX = {}
    _CRON_SCHEDULES = {}


async def unsubscribe_schedules() -> None:
    """Remove scheduler jobs before the addon or its provider shuts down."""
    global _CRON_SCHEDULES
    await _unsubscribe_cron_schedules(_CRON_SCHEDULES)
    _CRON_SCHEDULES = {}


async def _reconcile_cron_schedules(
    schedules: dict[str, PublishedVersion],
) -> bool:
    try:
        trigger = get_trigger("cron")
    except KeyError:
        return False
    current = _CRON_SCHEDULES
    for key, version in current.items():
        if key not in schedules:
            await trigger.unsubscribe(version)
    for key, version in schedules.items():
        previous = current.get(key)
        if previous == version:
            continue
        if previous is not None:
            await trigger.unsubscribe(previous)
        await trigger.subscribe(version)
    return True


async def _unsubscribe_cron_schedules(
    schedules: dict[str, PublishedVersion],
) -> None:
    try:
        trigger = get_trigger("cron")
    except KeyError:
        return
    for version in schedules.values():
        with contextlib.suppress(Exception):
            await trigger.unsubscribe(version)


def _trigger_nodes(definition: object) -> list[_TriggerNode]:
    """Los nodos trigger de una definición publicada.

    `compile_graph` ya valida la forma al publicar, así que aquí no se repite la
    validación: una versión publicada que no se deja leer es un bug de
    publicacion, no algo que este camino tenga que tapar.
    """
    try:
        graph = AutomationGraph.model_validate(restore_definition(definition))
    except Exception as exc:  # noqa: BLE001 — una versión corrupta no tumba el índice
        logger.error(f"automations intake: definición ilegible: {exc!r}")
        return []
    return [
        _TriggerNode(id=node.id, type=node.type, config=node.config)
        for node in graph.nodes
        if node.is_trigger
    ]


async def deliver(*, trigger_type: str, event: JsonObject) -> int:
    """Entrega un evento a las automatizaciones live suscritas a ese trigger.

    Devuelve cuántas ejecuciones encoló. Un suscriptor que revienta no impide
    que los demás reciban el evento: `_call_listeners` no aísla por listener
    (`core/events/__init__.py:85-92`), así que el aislamiento hay que hacerlo
    aquí, explícitamente.
    """
    owner_id = event.get("user_id")
    if not isinstance(owner_id, int) or isinstance(owner_id, bool):
        logger.warning("automations intake: evento sin user_id, nadie suscrito")
        return 0

    subscriptions = subscriptions_for(trigger_type, owner_id)
    fired = 0
    for sub in subscriptions:
        try:
            if await _fire(sub, event):
                fired += 1
        except Exception as exc:  # noqa: BLE001 — por suscripción, no por lote
            logger.error(
                f"automations intake: suscripción {sub.key} falló: {exc!r}"
            )
    return fired


async def _fire(sub: Subscription, event: JsonObject) -> bool:
    trigger = get_trigger(sub.type)
    settings = validate_trigger_config(sub.type, sub.config)

    # El edge vive en el trigger, no aquí: es su config la que dice qué es un
    # cruce. Un trigger sin `should_fire` no tiene umbral, así que dispara
    # siempre — que es lo correcto para `cron` y `webhook` cuando lleguen aquí.
    guard = getattr(trigger, "should_fire", None)
    if guard is not None:
        if not await guard(event, settings, sub.key):
            return False

    # `TriggerEnvelope` es un TypedDict, no una clase: se accede por clave.
    normalized = await trigger.normalize(event, cast(JsonObject, settings))
    event_key = normalized["event_key"]
    service = resolve(IdempotencyService)
    execution, error = await service.claim_event(
        automation_id=sub.automation_id,
        automation_version_id=sub.version_id,
        mode="live",
        trigger_id=sub.node_id,
        trigger_type=sub.type,
        event_key=event_key,
    )
    if error:
        return False

    payload_key = getattr(execution, "event_id", None) or event_key
    envelope_cache.put(payload_key, normalized["envelope"])

    # Después de la fila, nunca antes: una ejecución encolada y luego revertida
    # es un run que toca datos de una transacción muerta. Si el publish falla la
    # fila queda `queued` y `recover_queued()` la reclama.
    get_dispatcher().publish(execution.uid)
    return True


__all__ = [
    "Subscription",
    "clear",
    "deliver",
    "indexed_count",
    "refresh",
    "subscriptions_for",
    "unsubscribe_schedules",
]
