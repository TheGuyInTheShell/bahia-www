"""Tipos de entrada y salida de la API de Workspaces.

Los schemas de dominio viven en el módulo; aquí solo viven los cuerpos de
la capa HTTP que no son de dominio.
"""

from typing import Any

from pydantic import BaseModel, Field


class IdempotencyHeader(BaseModel):
    """Documenta la cabecera obligatoria en las mutaciones.

    No es un cuerpo: describe el contrato de la cabecera
    ``Idempotency-Key``, que es obligatoria en mensajes, ediciones y
    promociones.
    """

    key: str = Field(min_length=1, max_length=128)


class MessageAccepted(BaseModel):
    """Respuesta de un mensaje dirigido.

    ``reply`` solo está presente si la operación terminó dentro del
    timeout de la petición.
    """

    message: dict[str, Any]
    operation: dict[str, Any]
    status: str
    reply: dict[str, Any] | None = None
    index_status: str | None = None


class MembershipStateResponse(BaseModel):
    workspace_id: int
    user_id: int
    capabilities: list[str]
    role: str
    status: str
    actor_profile_required: bool
    actor_profile: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    """Sobre de error del contrato."""

    error: dict[str, Any]


class OperationReject(BaseModel):
    """Motivo opcional para descartar una propuesta pendiente."""

    reason: str = ""
