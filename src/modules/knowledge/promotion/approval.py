"""Política de aprobación de las promociones globales.

Dos decisiones de configuración, ambas desactivadas por defecto:

- **aprobación adicional del owner**: cuando está activa, una promoción
  necesita una segunda confirmación además de la del owner del workspace;
- **capacidad administrativa ``knowledge_editor``**: la edición directa
  del corpus global. La administra el backend, está separada de los roles
  de workspace y no se deduce de ningún rol.
"""

from dataclasses import dataclass
from typing import Iterable

from core.config.settings import settings

from ...workspaces.capabilities import CAPABILITY_KNOWLEDGE_EDITOR


@dataclass(frozen=True)
class ApprovalPolicy:
    """Reglas de aprobación del corpus global."""

    admin_approval_required: bool = False
    knowledge_editor_enabled: bool = False

    @classmethod
    def from_settings(cls) -> "ApprovalPolicy":
        """Política vigente según la configuración del servidor."""
        return cls(
            admin_approval_required=settings.KNOWLEDGE_ADMIN_APPROVAL_REQUIRED,
            knowledge_editor_enabled=settings.KNOWLEDGE_EDITOR_ENABLED,
        )

    def requires_admin_approval(self) -> bool:
        """¿La promoción necesita una aprobación adicional?"""
        return self.admin_approval_required

    def can_edit_globally(self, capabilities: Iterable[str]) -> bool:
        """¿El usuario puede editar el corpus global?

        Solo con la capacidad administrativa explícita y con la
        capacidad habilitada en el servidor. Ningún rol de workspace la
        concede.
        """
        if not self.knowledge_editor_enabled:
            return False
        return CAPABILITY_KNOWLEDGE_EDITOR in set(capabilities or ())
