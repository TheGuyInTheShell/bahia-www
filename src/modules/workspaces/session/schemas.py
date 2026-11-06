"""Schemas del módulo de ChatSession."""

from datetime import datetime

from pydantic import BaseModel


class ChatSessionCreate(BaseModel):
    actor_profile_id: int
    kind: str = "user"


class ChatSessionRead(BaseModel):
    id: int
    workspace_id: int
    owner_user_id: int
    actor_profile_id: int | None = None
    kind: str
    status: str
    created_at: datetime | None = None


class RecipientSessionRead(BaseModel):
    """Sesión destinataria visible para dirigir mensajes.

    El catálogo no revela nombres, correos ni mensajes: expone solo el
    título y la descripción de conocimiento del Actor para elegir destino.
    """

    session_id: int
    actor_id: int
    actor_title: str
    knowledge_description: str
    user_id: int
    created_at: datetime | None = None
