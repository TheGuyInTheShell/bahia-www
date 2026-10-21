"""Reconciliación entre Git y la base de datos.

Un commit de Git y la fila que lo describe no se confirman en la misma
transacción: Git es el canónico. Si la escritura posterior falla, el
documento queda confirmado y la base puede quedar detrás.

La reconciliación corrige esa divergencia **por operation ID y hash de
contenido**: comprueba si el commit existe, si la fila lo refleja y, si
no, la actualiza. Nunca crea un segundo commit: el commit ya existe y no
se duplica.
"""

from dataclasses import dataclass, field
from enum import Enum

from ...documents.git.services import GitService


class ReconciliationState(str, Enum):
    """Estado de un documento frente a su commit."""

    CONSISTENT = "consistent"
    MISSING_COMMIT = "missing_commit"
    MISSING_RECORD = "missing_record"
    STALE_RECORD = "stale_record"


@dataclass(frozen=True)
class ReconciliationReport:
    """Resultado de reconciliar una operación."""

    operation_id: str
    state: ReconciliationState
    commit: str = ""
    path: str = ""
    repaired: bool = False
    details: list[str] = field(default_factory=list)


class ReconciliationService:
    """Reconcilia el estado de Git con los registros de la base."""

    def __init__(self, git: GitService, document_repository=None, operation_repository=None):
        self._git = git
        self._documents = document_repository
        self._operations = operation_repository

    def check_commit(self, commit: str) -> bool:
        """¿Existe el commit en el repositorio?"""
        if not commit:
            return False
        result = self._git._run("cat-file", "-e", f"{commit}^{{commit}}", check=False)
        return result.returncode == 0

    async def reconcile_document(
        self,
        document_id: int,
        path: str,
        commit: str,
        content_hash: str = "",
    ) -> ReconciliationReport:
        """Comprueba y repara el registro de un documento.

        Si el commit no existe, el documento no se ha confirmado: se dice
        y no se inventa. Si el commit existe y el registro va detrás, se
        actualiza la referencia. **Nunca se crea un commit nuevo.**
        """
        details: list[str] = []

        if not self.check_commit(commit):
            return ReconciliationReport(
                operation_id="",
                state=ReconciliationState.MISSING_COMMIT,
                path=path,
                details=[f"The commit {commit} does not exist in the repository."],
            )

        if self._documents is None:
            return ReconciliationReport(
                operation_id="",
                state=ReconciliationState.CONSISTENT,
                commit=commit,
                path=path,
            )

        record = await self._documents.get_document_ref(document_id)
        if record is None:
            return ReconciliationReport(
                operation_id="",
                state=ReconciliationState.MISSING_RECORD,
                commit=commit,
                path=path,
                details=["The document has no record in the database."],
            )

        if record.head_commit == commit and (
            not content_hash or record.content_hash == content_hash
        ):
            return ReconciliationReport(
                operation_id="",
                state=ReconciliationState.CONSISTENT,
                commit=commit,
                path=path,
            )

        await self._documents.update_index_status(record.id, record.index_status)
        await self._documents.upsert_document_ref(
            workspace_id=record.workspace_id,
            path=record.path,
            git_repo_id=record.git_repo_id,
            head_commit=commit,
            content_hash=content_hash or record.content_hash,
        )
        details.append("The record was updated to point at the existing commit.")

        return ReconciliationReport(
            operation_id="",
            state=ReconciliationState.STALE_RECORD,
            commit=commit,
            path=path,
            repaired=True,
            details=details,
        )

    async def reconcile_operation(
        self,
        operation_id: int,
        commit: str,
        result_ref: str = "",
    ) -> ReconciliationReport:
        """Reconcilia una operación con el commit que produjo.

        La operación se marca como completada apuntando al commit
        existente. No se vuelve a aplicar la mutación.
        """
        if self._operations is None:
            return ReconciliationReport(
                operation_id=str(operation_id),
                state=ReconciliationState.CONSISTENT,
                commit=commit,
            )

        if not self.check_commit(commit):
            return ReconciliationReport(
                operation_id=str(operation_id),
                state=ReconciliationState.MISSING_COMMIT,
                details=[f"The commit {commit} does not exist in the repository."],
            )

        operation = await self._operations.get_operation(operation_id)
        if operation is None:
            return ReconciliationReport(
                operation_id=str(operation_id),
                state=ReconciliationState.MISSING_RECORD,
                commit=commit,
            )

        if operation.result_ref == commit:
            return ReconciliationReport(
                operation_id=str(operation_id),
                state=ReconciliationState.CONSISTENT,
                commit=commit,
            )

        await self._operations.update_operation(
            operation_id, {"result_ref": commit, "status": "succeeded"}
        )
        return ReconciliationReport(
            operation_id=str(operation_id),
            state=ReconciliationState.STALE_RECORD,
            commit=commit,
            repaired=True,
            details=["The operation now points at the existing commit."],
        )
