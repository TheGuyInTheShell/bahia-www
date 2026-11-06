"""Schemas del módulo de Message."""

from datetime import datetime

from pydantic import BaseModel, Field


class MessageCreate(BaseModel):
    """Mensaje privado dirigido a dos sesiones explícitas.

    El remitente y el destinatario se eligen por sesión, nunca por Actor
    suelto: el servidor deriva los Actors de las sesiones validadas.
    """

    session_id: int
    recipient_session_id: int
    text: str
    correlation_id: str | None = None
    language: str | None = None
    context_refs: list[str] = Field(default_factory=list)


class MessageRead(BaseModel):
    id: int
    workspace_id: int
    session_id: int
    sender_user_id: int
    sender_actor_id: int | None = None
    recipient_session_id: int | None = None
    recipient_actor_id: int | None = None
    correlation_id: str | None = None
    operation_id: int | None = None
    body: str
    language: str = "en"
    kind: str
    status: str
    created_at: datetime | None = None


class MessagePage(BaseModel):
    """Página de historial con cursor opaco."""

    items: list[MessageRead]
    next_cursor: str | None = None
