"""El índice Markdown de Knowledge enlaza cada documento con su área.

La ruta canónica ``{categoría}/{área}/archivo.md`` identifica el área; la
publicación debe guardar esa referencia y no dejarla vacía.
"""

from typing import cast

import pytest

from src.modules.documents.commit_index.pipeline import KnowledgeMarkdownIndexer
from src.modules.documents.index.services import IndexService


class FakeIndex:
    async def prepare_markdown(self, document, content):
        raise AssertionError("persist should not prepare again")


class FakeDocuments:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def record_commit(self, **kwargs):
        self.calls.append(kwargs)
        return type("Document", (), {"id": 1})(), None


class FakeEmbeddings:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def index_document(self, **kwargs):
        self.calls.append(kwargs)
        return None, None


class Item:
    def __init__(self, path: str) -> None:
        self.path = path
        self.content_hash = "hash"
        self.ready = True
        self.chunks = []
        self.model_id = "model"
        self.model_version = "1"
        self.dimensions = 2


def build_indexer(area_for_path=None):
    documents = FakeDocuments()
    embeddings = FakeEmbeddings()
    indexer = KnowledgeMarkdownIndexer(
        cast(IndexService, FakeIndex()), documents, embeddings, area_for_path
    )
    return indexer, documents, embeddings


async def persist(indexer, path: str):
    return await indexer.persist(
        [Item(path)],
        scope="knowledge",
        repo_ref="knowledge",
        workspace_id=None,
        commit_sha="abc123",
        db=object(),
    )


@pytest.mark.asyncio
async def test_persist_records_the_area_resolved_from_the_path():
    seen: list[str] = []

    async def area_for_path(path, db):
        seen.append(path)
        return 7

    indexer, documents, embeddings = build_indexer(area_for_path)

    status = await persist(indexer, "decisions/sistemas/vector-store.md")

    assert status == "ready"
    assert documents.calls[0]["area_id"] == 7
    assert seen == ["decisions/sistemas/vector-store.md"]
    assert embeddings.calls[0]["document_ref_id"] == 1


@pytest.mark.asyncio
async def test_persist_without_a_resolver_keeps_the_area_empty():
    indexer, documents, _embeddings = build_indexer()

    await persist(indexer, "decisions/sistemas/vector-store.md")

    assert documents.calls[0]["area_id"] is None
