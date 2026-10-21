"""Índice de embeddings del corpus.

El índice es derivado: un fallo de indexación deja el documento
confirmado y el índice `stale`. Reindexar requiere una petición
explícita.
"""

from pathlib import Path

import pytest

from src.modules.ai.embedding.services import LocalEmbeddingProvider
from src.modules.documents.constants import INDEX_READY, INDEX_STALE
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.index.services import IndexService
from src.modules.documents.search.services import DocumentService


class FailingProvider(LocalEmbeddingProvider):
    """Provider que siempre falla: simula un fallo de embeddings."""

    async def embed(self, input):  # noqa: ANN001, ANN201
        from src.modules.ai.errors import ProviderUnavailableError

        raise ProviderUnavailableError("The embedding model is not available.")


@pytest.fixture
def git(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "workspace", repo_id="workspace-1")
    service.ensure_repository()
    return service


def context() -> CommitContext:
    return CommitContext(
        user_id=1,
        user_label="Ana",
        operation_id="op-1",
    )


class TestIndexSync:
    @pytest.mark.asyncio
    async def test_a_successful_index_leaves_the_document_fresh(self, git):
        git.write_atomic("reports/daily.md", "# Informe\ncontenido\n")
        git.commit(["reports/daily.md"], "Informe", context())

        documents = DocumentService(git)
        summary = documents.read_document("reports/daily.md")
        service = IndexService(git)

        outcome = await service.index_document(summary, "# Informe\ncontenido\n")

        assert outcome.fresh is True
        assert outcome.status == INDEX_READY
        assert outcome.chunks >= 1
        assert outcome.model_id
        assert outcome.model_version

    @pytest.mark.asyncio
    async def test_a_failing_index_leaves_the_document_committed(self, git):
        """El fallo de indexación nunca revierte el commit."""
        git.write_atomic("reports/daily.md", "# Informe\ncontenido\n")
        git.commit(["reports/daily.md"], "Informe", context())
        head = git.head_commit()

        documents = DocumentService(git)
        summary = documents.read_document("reports/daily.md")
        service = IndexService(git, provider=FailingProvider())

        outcome = await service.index_document(summary, "# Informe\ncontenido\n")

        assert outcome.fresh is False
        assert outcome.status == INDEX_STALE
        assert outcome.reason_codes
        assert git.head_commit() == head
        assert git.read("reports/daily.md") == "# Informe\ncontenido\n"

    @pytest.mark.asyncio
    async def test_the_chunking_is_bound_to_the_content_hash(self, git):
        provider = LocalEmbeddingProvider()
        service = IndexService(git, provider=provider)

        first = provider.chunk("texto", "hash-a")
        second = provider.chunk("texto", "hash-b")

        assert first[0][0] != second[0][0]

    @pytest.mark.asyncio
    async def test_a_reindex_is_explicit(self, git):
        """Reindexar es una acción explícita, no un efecto colateral."""
        git.write_atomic("reports/daily.md", "# Informe\n")
        git.commit(["reports/daily.md"], "Informe", context())

        documents = DocumentService(git)
        summary = documents.read_document("reports/daily.md")
        service = IndexService(git, provider=FailingProvider())

        stale = await service.index_document(summary, "# Informe\n")
        assert stale.status == INDEX_STALE

        recovered = await IndexService(git).index_document(
            summary, "# Informe\n"
        )
        assert recovered.status == INDEX_READY
