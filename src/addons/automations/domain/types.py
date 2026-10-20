"""Tipos de dominio del addon automations (spec 020, Phase 0).

Frontera estable: el contrato JSON es la fuente de verdad; Python y
TypeScript mantienen representaciones equivalentes sin depender entre sí.
Sin `Any` en payloads: `JsonValue`/`JsonObject` + narrow explícito.
Baseline Python >=3.11 (sin sintaxis `type Alias` de 3.12).
"""

from __future__ import annotations

from typing import Literal, TypedDict, cast
from uuid import UUID

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1

JsonPrimitive = str | int | float | bool | None
JsonValue = JsonPrimitive | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject = dict[str, JsonValue]

AutomationStatus = Literal["draft", "published", "disabled", "archived"]
VersionState = Literal["draft", "published", "archived"]
ExecutionMode = Literal["test", "live"]
ExecutionStatus = Literal[
    "queued", "running", "waiting", "retrying",
    "completed", "completed_with_errors", "failed", "cancelled",
]
NodeStatus = Literal[
    "pending", "running", "waiting", "retrying",
    "completed", "completed_with_errors", "failed", "skipped",
]
ErrorType = Literal["trigger", "node", "code"]
# Component types are extension points. Concrete values are discovered from
# manifests and validated by the runtime registry; this domain must not
# enumerate a connector's node or trigger names.
TriggerType = str
AccessLevel = Literal["viewer", "runner", "editor", "manager"]
NodeType = str


class NodeEnvelope(TypedDict):
    data: list[JsonObject]
    error: str | None


class NodeEnvelopeModel(BaseModel):
    """Validador Pydantic del envelope canónico `{data, error}`."""

    # ponytail: `list[dict]` en vez del alias recursivo `JsonValue` —
    # Pydantic no resuelve la recursión implícita; el narrow fino ya lo
    # hizo `validate_envelope` antes de construir el modelo.
    data: list[dict] = Field(default_factory=list)
    error: str | None = None


def validate_envelope(payload: object) -> NodeEnvelope:
    """Valida un payload externo y lo estrecha a `NodeEnvelope`.

    Rechaza arrays, strings, `undefined`/None raíz y errores no string,
    por contrato (contracts/typing.md). Lanza `ValueError` con código estable.
    """
    if not isinstance(payload, dict):
        raise ValueError("envelope_invalid: envelope must be an object")
    obj = cast(dict[str, object], payload)
    if "data" not in obj or "error" not in obj:
        raise ValueError("envelope_invalid: envelope requires data and error")
    data = obj["data"]
    error = obj["error"]
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise ValueError("envelope_invalid: data must be an array of objects")
    if error is not None and not isinstance(error, str):
        raise ValueError("envelope_invalid: error must be None | String")
    items: list[JsonObject] = [cast(JsonObject, item) for item in data]
    return NodeEnvelope(data=items, error=error)


__all__ = [
    "SCHEMA_VERSION",
    "UUID",
    "JsonPrimitive",
    "JsonValue",
    "JsonObject",
    "NodeEnvelope",
    "NodeEnvelopeModel",
    "AutomationStatus",
    "VersionState",
    "ExecutionMode",
    "ExecutionStatus",
    "NodeStatus",
    "ErrorType",
    "TriggerType",
    "AccessLevel",
    "NodeType",
    "validate_envelope",
]
