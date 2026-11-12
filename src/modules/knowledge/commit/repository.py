"""Repositorio de la operación de commit a Knowledge.

Única capa que toca la base de datos para el estado del flujo de commit. La
operación conserva su snapshot multi-documento (documentos preparados,
aclaración y decisión) en la misma fila única por ``(user_id, operation_id)``.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import KnowledgeCommitOperation
from .schemas import (
    CommitCheckpoint,
    CommitClarification,
    CommitDecision,
    CommitJournal,
    CommitOperationSnapshot,
    CommitOperationState,
    PreparedCommitDocument,
)

#: Campos del snapshot que se escriben juntos en la columna JSON.
_SNAPSHOT_FIELDS = (
    "stage",
    "documents",
    "checkpoints",
    "clarification",
    "decision",
    "journal",
)


class KnowledgeCommitOperationRepository(Repository):
    @injectable
    async def get_by_operation_id(
        self,
        user_id: int,
        operation_id: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[CommitOperationState]:
        stmt = select(KnowledgeCommitOperation).where(
            KnowledgeCommitOperation.user_id == user_id,
            KnowledgeCommitOperation.operation_id == operation_id,
            KnowledgeCommitOperation.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def create(
        self,
        user_id: int,
        operation_id: str,
        content: str,
        documents: tuple[PreparedCommitDocument, ...] = (),
        clarification: CommitClarification | None = None,
        decision: CommitDecision | None = None,
        stage: str = "",
        checkpoints: tuple[CommitCheckpoint, ...] = (),
        journal: CommitJournal | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[CommitOperationState]:
        snapshot = CommitOperationSnapshot(
            stage=stage,
            documents=tuple(documents),
            checkpoints=tuple(checkpoints),
            clarification=clarification,
            decision=decision,
            journal=journal,
        )
        row = KnowledgeCommitOperation(
            user_id=user_id,
            operation_id=operation_id,
            content=content,
            snapshot=snapshot.to_record(),
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def update(
        self,
        row_id: int,
        data: dict,
        db: AsyncSession = Depends(get_async_db),
        *,
        user_id: int | None = None,
    ) -> Optional[CommitOperationState]:
        """Actualiza la operación, opcionalmente solo si pertenece a ``user_id``."""
        row = await KnowledgeCommitOperation.find_one(db, row_id)
        if row is None or (user_id is not None and row.user_id != user_id):
            return None

        changes = dict(data)
        if any(field in changes for field in _SNAPSHOT_FIELDS):
            current = CommitOperationSnapshot.from_record(
                getattr(row, "snapshot", None)
            )
            updates = {
                field: changes.pop(field)
                for field in _SNAPSHOT_FIELDS
                if field in changes
            }
            snapshot = CommitOperationSnapshot.model_validate(
                {**current.to_record(), **updates}
            )
            row.snapshot = snapshot.to_record()

        for field, value in changes.items():
            setattr(row, field, value)
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> CommitOperationState:
        snapshot = CommitOperationSnapshot.from_record(
            getattr(row, "snapshot", None)
        )
        return CommitOperationState(
            id=row.id,
            user_id=row.user_id,
            operation_id=row.operation_id,
            status=row.status,
            needs=row.needs,
            content=row.content,
            prepared_content=row.prepared_content,
            document_type=row.document_type,
            category=row.category,
            area=row.area,
            type_confidence=row.type_confidence,
            area_confidence=row.area_confidence,
            normalized=row.normalized,
            model=row.model,
            path=row.path,
            commit_sha=row.commit_sha,
            failure_code=row.failure_code,
            documents=snapshot.documents,
            clarification=snapshot.clarification,
            decision=snapshot.decision,
            stage=snapshot.stage,
            checkpoints=snapshot.checkpoints,
            journal=snapshot.journal,
        )
