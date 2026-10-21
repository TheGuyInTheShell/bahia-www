"""Reconciliación entre Git y la base de datos.

Un commit de Git y la fila que lo describe no se confirman en la misma
transacción. Si la escritura posterior falla, el documento queda
confirmado y la base puede quedar detrás. La reconciliación corrige esa
divergencia **sin duplicar el commit**.
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.workspaces.recovery.services import (
    ReconciliationService,
    ReconciliationState,
)


@pytest.fixture
def git(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "workspace", repo_id="workspace-1")
    service.ensure_repository()
    service.write_atomic("reports/daily.md", "# Informe\ncontenido\n")
    service.commit(
        ["reports/daily.md"],
        "Informe",
        CommitContext(user_id=1, user_label="Ana", operation_id="op-1"),
    )
    return service


def context() -> CommitContext:
    return CommitContext(user_id=1, user_label="Ana", operation_id="op-2")


class TestReconciliation:
    def test_an_existing_commit_is_recognised(self, git):
        service = ReconciliationService(git)

        assert service.check_commit(git.head_commit()) is True

    def test_a_missing_commit_is_reported(self, git):
        service = ReconciliationService(git)

        assert service.check_commit("0" * 40) is False

    @pytest.mark.asyncio
    async def test_a_document_without_commit_is_reported(self, git):
        service = ReconciliationService(git)

        report = await service.reconcile_document(1, "reports/daily.md", "0" * 40)

        assert report.state == ReconciliationState.MISSING_COMMIT
        assert report.repaired is False
        assert report.details

    @pytest.mark.asyncio
    async def test_a_consistent_document_needs_no_repair(self, git):
        repository = AsyncMock()
        repository.get_document_ref = AsyncMock(
            return_value=MagicMock(
                id=1,
                workspace_id=7,
                path="reports/daily.md",
                git_repo_id="workspace-1",
                head_commit=git.head_commit(),
                content_hash="hash",
                index_status="ready",
            )
        )
        service = ReconciliationService(git, document_repository=repository)

        report = await service.reconcile_document(
            1, "reports/daily.md", git.head_commit(), content_hash="hash"
        )

        assert report.state == ReconciliationState.CONSISTENT
        assert report.repaired is False
        repository.upsert_document_ref.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_stale_record_is_repaired_without_a_new_commit(self, git):
        repository = AsyncMock()
        repository.get_document_ref = AsyncMock(
            return_value=MagicMock(
                id=1,
                workspace_id=7,
                path="reports/daily.md",
                git_repo_id="workspace-1",
                head_commit="old-commit",
                content_hash="hash",
                index_status="stale",
            )
        )
        service = ReconciliationService(git, document_repository=repository)
        head_before = git.head_commit()

        report = await service.reconcile_document(
            1, "reports/daily.md", git.head_commit(), content_hash="hash"
        )

        assert report.state == ReconciliationState.STALE_RECORD
        assert report.repaired is True
        repository.upsert_document_ref.assert_awaited_once()
        assert git.head_commit() == head_before

    @pytest.mark.asyncio
    async def test_an_operation_is_reconciled_to_the_existing_commit(self, git):
        operations = AsyncMock()
        operations.get_operation = AsyncMock(
            return_value=MagicMock(id=5, result_ref="otro-commit")
        )
        service = ReconciliationService(git, operation_repository=operations)
        head_before = git.head_commit()

        report = await service.reconcile_operation(5, git.head_commit())

        assert report.state == ReconciliationState.STALE_RECORD
        assert report.repaired is True
        operations.update_operation.assert_awaited_once()
        assert git.head_commit() == head_before

    @pytest.mark.asyncio
    async def test_a_consistent_operation_needs_no_repair(self, git):
        operations = AsyncMock()
        operations.get_operation = AsyncMock(
            return_value=MagicMock(id=5, result_ref=git.head_commit())
        )
        service = ReconciliationService(git, operation_repository=operations)

        report = await service.reconcile_operation(5, git.head_commit())

        assert report.state == ReconciliationState.CONSISTENT
        operations.update_operation.assert_not_called()
