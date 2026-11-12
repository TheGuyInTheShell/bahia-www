"""Aplicación de una propuesta de edición.

Aplicar es un paso distinto de proponer. Solo llega aquí una propuesta
validada, y el resultado es **exactamente un commit por operación** o
cero commits.

Si el HEAD avanzó desde la revisión sobre la que se propuso, se intenta
la fusión de tres vías: si los cambios no se solapan, se fusionan y se
confirma; si se solapan, se conserva el estado actual y se devuelve el
contexto para reformular.
"""

from ..constants import TRAILER_SOURCE
from ..errors import MergeConflictError, RevisionConflictError
from ..git.schemas import CommitContext, CommitResult, MergeResult
from ..git.services import GitService
from ..proposal.schemas import EditProposal
from ..proposal.validation import ValidationService
from typing import Protocol


class ConflictResolver(Protocol):
    """Resolución propuesta para un conflicto externo de contenido."""

    async def resolve(
        self,
        *,
        path: str,
        base: str,
        current: str,
        incoming: str,
    ) -> str | None: ...


class EditService:
    """Escribe una propuesta validada en el corpus canónico."""

    def __init__(self, git: GitService):
        self._git = git

    def apply(
        self,
        proposal: EditProposal,
        context: CommitContext,
        message: str = "",
    ) -> CommitResult:
        """Aplica la propuesta y confirma un único commit.

        La edición congela la cola del repositorio: ninguna promoción puede
        escribir entre la lectura, la fusión y el commit.

        Lanza ``RevisionConflictError`` cuando el HEAD avanzó y los
        cambios se solapan: en ese caso el documento conserva su estado
        actual y quien lo pidió puede reformular.
        """
        with self._git.writer.exclusive():
            return self._apply_locked(proposal, context, message)

    def _apply_locked(
        self,
        proposal: EditProposal,
        context: CommitContext,
        message: str = "",
    ) -> CommitResult:
        expected_head = proposal.base_commit
        current_head = self._git.head_commit_for(proposal.path)

        content = proposal.proposed_content
        if current_head and expected_head and current_head != expected_head:
            base_content = proposal.base_content
            current_content = self._git.read(proposal.path)
            merge: MergeResult = self._git.merge_three_way(
                proposal.path, base_content, current_content, proposal.proposed_content
            )
            if merge.conflict:
                raise RevisionConflictError(
                    "The document changed and the changes overlap."
                )
            content = merge.merged

        return self._commit(proposal, content, context, message)

    def _commit(
        self,
        proposal: EditProposal,
        content: str,
        context: CommitContext,
        message: str = "",
    ) -> CommitResult:
        """Escribe el contenido ya decidido y confirma el único commit."""
        self._git.write_atomic(proposal.path, content)
        commit_context = context
        if not commit_context.source:
            commit_context = CommitContext(
                user_id=context.user_id,
                user_label=context.user_label,
                actor_profile_id=context.actor_profile_id,
                actor_title=context.actor_title,
                session_id=context.session_id,
                operation_id=context.operation_id,
                source=proposal.path,
                extra={TRAILER_SOURCE: proposal.path, **context.extra},
            )

        return self._git.commit(
            paths=[proposal.path],
            message=message or f"Update {proposal.path}",
            context=commit_context,
            expected_head=self._git.head_commit(),
        )

    async def apply_or_conflict(
        self,
        proposal: EditProposal,
        context: CommitContext,
        message: str = "",
        resolver: ConflictResolver | None = None,
    ) -> tuple[CommitResult | None, MergeResult | None]:
        """Aplica la propuesta o devuelve el contexto del conflicto.

        Variante que no lanza: el controller decide cómo presentar el
        conflicto al cliente. En un solapamiento, un resolver LLM opcional
        recibe base/actual/entrante; su resultado se revalida contra la ruta y
        el esquema OKF antes de escribir. El resolver se ejecuta fuera de la
        cola del repositorio y, al readmitirla, se comprueba que el documento
        no haya vuelto a cambiar.
        """
        expected_head = proposal.base_commit
        current_head = self._git.head_commit_for(proposal.path)
        resolution: str | None = None
        observed_head = current_head

        if current_head and expected_head and current_head != expected_head:
            current_content = self._git.read(proposal.path)
            merge = self._git.merge_three_way(
                proposal.path,
                proposal.base_content,
                current_content,
                proposal.proposed_content,
            )
            if merge.conflict:
                if resolver is None:
                    return None, merge
                resolution = await resolver.resolve(
                    path=proposal.path,
                    base=proposal.base_content,
                    current=current_content,
                    incoming=proposal.proposed_content,
                )
                if not resolution or not self._valid_resolution(
                    proposal, resolution
                ):
                    return None, merge

        with self._git.writer.exclusive():
            if resolution is not None:
                if (
                    self._git.head_commit_for(proposal.path)
                    != observed_head
                ):
                    current_content = self._git.read(proposal.path)
                    merge = self._git.merge_three_way(
                        proposal.path,
                        proposal.base_content,
                        current_content,
                        proposal.proposed_content,
                    )
                    return None, merge
                return self._commit(proposal, resolution, context, message), None

            commit = self._apply_locked(proposal, context, message)
            return commit, None

    def _valid_resolution(
        self, proposal: EditProposal, content: str
    ) -> bool:
        """Revalida la resolución antes de confirmarla."""
        validator = ValidationService(self._git)
        reasons = validator.validate_path(proposal.path)
        reasons.extend(validator.validate_okf(content))
        return not reasons
