"""Módulo: Workspaces.

Base de Workspaces: workspaces, membresías, perfiles contextuales de Actor,
invitaciones, sesiones, mensajes, operaciones, auditoría, referencias
documentales e índice de embeddings.

Cada concepto vive en su propio submódulo con sus `models.py`,
`schemas.py`, `repository.py` y `services.py`. El padre guarda lo
transversal: las capacidades del dominio, el códec de cursores, los errores
base y el service de autorización.
"""

from .capabilities import (
    CAPABILITY_EDIT,
    CAPABILITY_KNOWLEDGE_EDITOR,
    CAPABILITY_OWNER,
    CAPABILITY_PROMOTE,
    CAPABILITY_READ,
    capabilities_for_role,
    has_capability,
    missing_capabilities,
)
from .cursor import decode_cursor, encode_cursor

__all__ = [
    "CAPABILITY_EDIT",
    "CAPABILITY_KNOWLEDGE_EDITOR",
    "CAPABILITY_OWNER",
    "CAPABILITY_PROMOTE",
    "CAPABILITY_READ",
    "capabilities_for_role",
    "decode_cursor",
    "encode_cursor",
    "has_capability",
    "missing_capabilities",
]
