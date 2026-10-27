"""Índice de embeddings del corpus.

El índice es derivado: un fallo de indexación deja el documento
confirmado y el índice `stale`. Reindexar requiere una petición
explícita.
"""

from pathlib import Path

import pytest

from src.modules.ai.embedding.services import (
    LocalEmbeddingProvider,
    OpenRouterEmbeddingProvider,
)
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


@pytest.fixture(autouse=True)
def disable_openrouter_by_default(monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")


class TestIndexSync:
    def test_openrouter_is_selected_when_configured(self, git, monkeypatch):
        from core.config.settings import settings

        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")

        service = IndexService(git)

        assert isinstance(service.provider, OpenRouterEmbeddingProvider)
        assert service.provider.model_id == "baai/bge-m3"
        assert service.provider.dimensions == 1024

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

    @pytest.mark.asyncio
    async def test_index_reads_current_openrouter_options_for_each_new_index(self, git, monkeypatch):
        from unittest.mock import AsyncMock

        from core.config.settings import settings
        from src.modules.ai.configuration import OpenRouterSettings
        import src.modules.documents.index.services as index_module

        git.write_atomic("reports/daily.md", "contenido")
        git.commit(["reports/daily.md"], "Informe", context())
        summary = DocumentService(git).read_document("reports/daily.md")
        config = OpenRouterSettings(
            base_url="https://eu.openrouter.ai/api/v1",
            embedding_model="custom/vector-model",
            embedding_version="9",
            embedding_dimensions=16,
        )
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
        received = []

        def provider_factory(current=None):
            if current is not None:
                received.append(current)
            current = current or OpenRouterSettings()
            return LocalEmbeddingProvider(
                model_id=current.embedding_model,
                model_version=current.embedding_version,
                dimensions=current.embedding_dimensions,
            )

        monkeypatch.setattr(index_module, "configured_embedding_provider", provider_factory)
        service = IndexService(git)
        monkeypatch.setattr(
            service.AIConfigurationService,
            "get_openrouter_settings",
            AsyncMock(return_value=(config, None)),
        )

        outcome = await service.index_document(summary, "contenido")

        assert outcome.status == INDEX_READY
        assert outcome.model_id == "custom/vector-model"
        assert outcome.model_version == "9"
        assert received == [config]
