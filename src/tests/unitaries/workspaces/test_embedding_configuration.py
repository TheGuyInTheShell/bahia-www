from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.embedding.services import EmbeddingService


@pytest.mark.asyncio
async def test_mark_all_stale_delegates_to_the_embedding_repository():
    service = EmbeddingService()
    service.EmbeddingRepository = AsyncMock()
    service.EmbeddingRepository.mark_all_stale.return_value = 4

    changed, error = await service.mark_all_stale()

    assert error is None
    assert changed == 4


@pytest.mark.asyncio
async def test_list_embeddings_excludes_stale_vectors_until_explicit_reindex():
    service = EmbeddingService()
    ready = SimpleNamespace(status="ready")
    stale = SimpleNamespace(status="stale")
    service.EmbeddingRepository = AsyncMock()
    service.EmbeddingRepository.get_by_document.return_value = [ready, stale]

    embeddings, error = await service.list_embeddings(42)

    assert error is None
    assert embeddings == [ready]
