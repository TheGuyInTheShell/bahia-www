"""Base de los triggers: normalización de eventos y suscripción a versiones.

Un trigger no tiene puertos ni ramas; solo convierte un evento externo en el
envelope que el grafo entiende, y mantiene el juego de suscripciones de las
versiones publicadas. La normalización es común a los cuatro, así que vive
aquí en vez de repetirse por subclase.
"""

from __future__ import annotations

import hashlib
import json
from typing import ClassVar, cast

from src.addons.automations.config import ConfigurableMixin
from src.addons.automations.domain.types import JsonObject, NodeEnvelope, validate_envelope
from src.addons.automations.runtime.contracts import PublishedVersion, TriggerEnvelope
from src.addons.automations.runtime.registry import TriggerDefinition


class TriggerNormalizationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.safe_message = message
        super().__init__(f"{code}: {message}")


def event_key(event: JsonObject, fields: tuple[str, ...]) -> str:
    """La clave de idempotencia del evento.

    Se busca en `fields` por orden y, si ninguno viene, se hashea el payload
    entero. El hash es lo que evita que dos eventos sin identificador
    colisionen, y por eso el orden de `fields` lo decide cada subclase."""
    for field in fields:
        value = event.get(field)
        if value is not None and isinstance(value, (str, int, float, bool)):
            return str(value)
    try:
        payload = json.dumps(event, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError) as exc:
        raise TriggerNormalizationError(
            "trigger_event_invalid", "event is not JSON serializable"
        ) from exc
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def event_envelope(event: JsonObject) -> NodeEnvelope:
    """`data` como lista de registros si el evento la trae; si no, el evento
    entero como un único registro. Un webhook que manda un objeto plano entra
    igual que uno que manda un array."""
    data = event.get("data")
    if isinstance(data, list) and all(isinstance(item, dict) for item in data):
        records = cast("list[JsonObject]", data)
    else:
        records = [cast(JsonObject, dict(event))]
    try:
        return validate_envelope({"data": records, "error": None})
    except ValueError as exc:
        raise TriggerNormalizationError(
            "trigger_event_invalid", "event cannot form an envelope"
        ) from exc


class TriggerBase(ConfigurableMixin):
    """Un punto de entrada del grafo.

    Igual que `NodeBase`, la definición sale de los ClassVars: no hay una tabla
    donde el trigger y su metadata puedan separarse.
    """

    # Las claves que se prueban, en orden, antes de hashear el evento entero.
    key_fields: ClassVar[tuple[str, ...]] = ("id",)

    def __init__(self) -> None:
        self._subscribed: set[tuple[str, str]] = set()

    def definition(self) -> TriggerDefinition:
        return TriggerDefinition(
            type=self.type,
            version=self.version,
            label=self.label,
            description=self.description,
            icon=self.icon,
            configuration_schema=self.config_schema(),
        )

    async def normalize(
        self, event: JsonObject, config: JsonObject | None = None
    ) -> TriggerEnvelope:
        """Clave de idempotencia + envelope. La misma para los cuatro triggers:
        lo único que cambia entre ellos es `key_fields` y, en el webhook, la
        comprobación de firma previa."""
        configured_field = config.get("event_key_field") if config else None
        fields = self.key_fields
        if isinstance(configured_field, str) and configured_field:
            fields = (configured_field,) + tuple(
                field for field in self.key_fields if field != configured_field
            )
        return TriggerEnvelope(
            event_key=event_key(event, fields),
            envelope=event_envelope(event),
        )

    async def subscribe(self, version: PublishedVersion) -> None:
        self._subscribed.add((version["automation_id"], version["version_id"]))

    async def unsubscribe(self, version: PublishedVersion) -> None:
        self._subscribed.discard((version["automation_id"], version["version_id"]))


__all__ = [
    "TriggerBase",
    "TriggerNormalizationError",
    "event_envelope",
    "event_key",
]
