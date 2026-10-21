"""Schemas del módulo de autorización."""

from pydantic import BaseModel

from ..capabilities import CAPABILITY_KNOWLEDGE_EDITOR


class CapabilityState(BaseModel):
    """Capacidades concedidas al User autenticado."""

    workspace_id: int
    user_id: int
    capabilities: list[str]
    administrative: list[str] = []


class KnowledgeEditorState(BaseModel):
    """Estado de la capacidad administrativa global.

    ``knowledge_editor`` la administra el backend, está separada de los
    roles de workspace y viene desactivada por defecto.
    """

    enabled: bool = False
    capability: str = CAPABILITY_KNOWLEDGE_EDITOR
