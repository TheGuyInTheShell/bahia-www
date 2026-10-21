"""Capacidades y autorización.

La autorización se resuelve siempre por **User autenticado** y sus
capacidades dentro del Workspace. El Actor es contexto para el modelo y
nunca concede permisos: un Actor con una descripción que pida más de lo
permitido no cambia el resultado de ninguna comprobación.
"""

from typing import Iterable

# Capacidad de lectura: documentos, historial y mensajería dirigida.
CAPABILITY_READ = "read"
# Capacidad de edición: proponer y aplicar cambios en el Markdown del Workspace.
CAPABILITY_EDIT = "edit"
# Capacidad de promoción: llevar contenido del Workspace a Knowledge global.
CAPABILITY_PROMOTE = "promote"
# Capacidad de owner: administrar el Workspace, sus miembros y archivarlo.
CAPABILITY_OWNER = "owner"
# Capacidad administrativa global: edición directa del corpus global.
# La administra el backend, está separada de los roles de Workspace y viene
# desactivada por defecto.
CAPABILITY_KNOWLEDGE_EDITOR = "knowledge_editor"

# Capacidades que concede cada rol de Workspace.
READER_CAPABILITIES = (CAPABILITY_READ,)
EDITOR_CAPABILITIES = (CAPABILITY_READ, CAPABILITY_EDIT)
OWNER_CAPABILITIES = (CAPABILITY_READ, CAPABILITY_EDIT, CAPABILITY_PROMOTE, CAPABILITY_OWNER)

# Todo usuario autenticado que participa en un Workspace puede dirigir
# mensajes a otros Actors. La mensajería no exige `edit` ni `promote`.
MESSAGE_CAPABILITIES = (CAPABILITY_READ,)

# Capacidades que nunca se conceden por pertenencia a un Workspace.
ADMINISTRATIVE_CAPABILITIES = (CAPABILITY_KNOWLEDGE_EDITOR,)


def capabilities_for_role(role: str) -> list[str]:
    """Capacidades de un rol de Workspace."""
    if role == "owner":
        return list(OWNER_CAPABILITIES)
    if role == "editor":
        return list(EDITOR_CAPABILITIES)
    return list(READER_CAPABILITIES)


def has_capability(granted: Iterable[str], required: str) -> bool:
    """¿El conjunto de capacidades concedido incluye la exigida?

    ``knowledge_editor`` es administrativa y no se deduce de ningún rol de
    Workspace: solo se concede de forma explícita.
    """
    granted_set = set(granted or ())
    if required in ADMINISTRATIVE_CAPABILITIES:
        return required in granted_set
    return required in granted_set


def missing_capabilities(granted: Iterable[str], required: Iterable[str]) -> list[str]:
    """Capacidades exigidas que no están concedidas."""
    granted_set = set(granted or ())
    return [cap for cap in required if cap not in granted_set]
