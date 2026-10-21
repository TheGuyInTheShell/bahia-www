"""Propuesta de edición.

Una propuesta **no escribe**. Prepara el diff contra la revisión vigente
y devuelve la propuesta con su diff auditable. Aplicarla es un paso
distinto, con su propia validación y su propio commit.

El diff se calcula contra la revisión que el editor vio: si el HEAD
avanza después, la fusión de tres vías decide si el cambio todavía se
puede aplicar.
"""

from ..git.services import GitService
from .schemas import EditProposal


class ProposalService:
    """Prepara propuestas de cambio sobre el corpus canónico."""

    def __init__(self, git: GitService):
        self._git = git

    def propose(
        self,
        path: str,
        proposed_content: str,
        operation_id: str = "",
    ) -> EditProposal:
        """Prepara una propuesta de cambio sin escribir nada.

        Si el documento no existe, la propuesta parte de un contenido
        vacío: crear un documento es una propuesta como cualquier otra.
        """
        relative = self._git.relative_path(path)
        base_commit = self._git.head_commit_for(relative)
        base_content = self._git.read(relative) if self._git.exists(relative) else ""
        diff = self._git.diff_text(relative, base_content, proposed_content)

        return EditProposal(
            path=relative,
            base_commit=base_commit,
            base_content=base_content,
            proposed_content=proposed_content,
            diff=diff,
            operation_id=operation_id,
        )

    def current_revision(self, path: str) -> tuple[str, str]:
        """Revisión y contenido actuales de un documento."""
        relative = self._git.relative_path(path)
        content = self._git.read(relative) if self._git.exists(relative) else ""
        return self._git.head_commit_for(relative), content
