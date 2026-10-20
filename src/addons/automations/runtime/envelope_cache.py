"""Handoff del envelope entre el intake y el worker.

`automation_executions` no guarda el cuerpo del trigger a propósito: persistirlo
sería guardar el dato crudo del upstream, que es justo lo que
`domain/redaction.py` prohíbe. Pero sin payload el walk arranca con `data: []` y
una regla `data[0].price > P` se va por el puerto de else en silencio.

Así que el payload viaja en memoria, del `publish()` al `load_envelope()`: unos
milisegundos, el mismo proceso, la misma cola que ya era process-local
(`InMemoryExecutionQueue`). Lo que se persiste sigue siendo `event_id`, que sí
sirve para observabilidad y para el dedupe.

ponytail: ceiling documentado a propósito — con dos procesos worker, el que
consume puede no ser el que publicó y el envelope se pierde (la ejecución
corre, con `data: []`). Cuando eso sea real, la columna es
`automation_executions.trigger_payload_json` y este módulo desaparece.
"""

from __future__ import annotations

import time

from src.addons.automations.domain.types import JsonObject, NodeEnvelope

# El worker consume en segundos o se Libra del clave y lo vuelve a reclamar
# `recover_queued()`. Un TTL corto convierte una fuga en un retraso en vez de en
# una memoria que crece con cada tick del gestor para siempre.
TTL_SECONDS = 300.0

_PENDING: dict[str, tuple[float, NodeEnvelope]] = {}


def _sweep(now: float) -> None:
    for key, (expires_at, _) in list(_PENDING.items()):
        if expires_at <= now:
            _PENDING.pop(key, None)


def put(event_key: str, envelope: NodeEnvelope) -> None:
    if not event_key:
        return
    now = time.monotonic()
    _sweep(now)
    _PENDING[event_key] = (now + TTL_SECONDS, envelope)


def take(event_key: str) -> NodeEnvelope:
    """Consume el envelope pendiente de esa clave.

    `take` y no `get`: una clave se lee una vez por ejecución, y un evento
    reentregado con la misma clave debe arrancar vacío en vez de recibir dos
    veces el mismo precio.
    """
    if not event_key:
        return NodeEnvelope(data=[], error=None)
    _sweep(time.monotonic())
    entry = _PENDING.pop(event_key, None)
    if entry is None:
        return NodeEnvelope(data=[], error=None)
    return entry[1]


def envelope_for(event: JsonObject) -> NodeEnvelope:
    """El evento del gestor tal como lo verá el primer nodo.

    Un solo registro: el gestor archive una captura, y un `data[0]` es lo que
    la gramática de `decision` sabe leer. Los precios van como `float` porque
    `evaluate_rule` solo acepta `int | float` y devuelve `False` en silencio
    para cualquier otra cosa (`runtime/decision.py:30-32`).
    """
    return NodeEnvelope(data=[event], error=None)


def clear() -> None:
    _PENDING.clear()


__all__ = ["TTL_SECONDS", "clear", "envelope_for", "put", "take"]
