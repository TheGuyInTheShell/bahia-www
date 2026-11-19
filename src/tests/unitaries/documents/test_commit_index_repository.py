"""Índice de commits: registros memo/diff separados del índice Markdown.

La clave de unicidad es ``(repo_ref, commit_sha, kind)``: el mismo SHA en
Knowledge y en un Workspace son registros distintos y nunca se mezclan.
"""

from typing import cast

import pytest
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.documents.commit_index.models import (
    CommitIndexEmbedding,
    CommitIndexRecord,
)
from src.modules.documents.commit_index.repository import CommitIndexRepository
from src.modules.documents.commit_index.search_repository import (
    CommitIndexSearchRepository,
)


@pytest.fixture
async def commit_index_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(cast(Table, CommitIndexRecord.__table__).create)
        await connection.run_sync(cast(Table, CommitIndexEmbedding.__table__).create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as db:
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_commit_index_records_are_unique_by_repo_sha_and_kind(commit_index_db):
    records = CommitIndexRepository()
    first = await records.upsert_record(
        repo_ref="knowledge", commit_sha="a" * 40, scope="knowledge",
        kind="memo", content_md="Mensaje", content_hash="hash",
        operation_id="op-1", db=commit_index_db,
    )
    second = await records.upsert_record(
        repo_ref="knowledge", commit_sha="a" * 40, scope="knowledge",
        kind="memo", content_md="Mensaje editado", content_hash="hash-2",
        operation_id="op-1", db=commit_index_db,
    )
    assert first.id == second.id
    assert second.content_md == "Mensaje editado"

    other_scope = await records.upsert_record(
        repo_ref="workspace/equipo", commit_sha="a" * 40, scope="workspace",
        kind="memo", content_md="Mensaje", content_hash="hash",
        operation_id="op-1", db=commit_index_db,
    )

    assert other_scope.id != first.id
    assert other_scope.repo_ref == "workspace/equipo"


@pytest.mark.asyncio
async def test_replace_embeddings_keeps_only_the_current_chunks(commit_index_db):
    records = CommitIndexRepository()
    record = await records.upsert_record(
        repo_ref="knowledge", commit_sha="b" * 40, scope="knowledge",
        kind="diff", content_md="Diff", content_hash="hash",
        operation_id="op-2", db=commit_index_db,
    )

    await records.replace_embeddings(
        record.id,
        content_hash="hash",
        chunks=[
            {"chunk_id": "0", "chunk_text_hash": "t0", "vector": [1.0, 0.0]},
            {"chunk_id": "1", "chunk_text_hash": "t1", "vector": [0.0, 1.0]},
        ],
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=2,
        db=commit_index_db,
    )
    await records.replace_embeddings(
        record.id,
        content_hash="hash-2",
        chunks=[
            {"chunk_id": "0", "chunk_text_hash": "t2", "vector": [0.5, 0.5]},
        ],
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=2,
        db=commit_index_db,
    )

    current = await records.list_embeddings(record.id, db=commit_index_db)
    ready = await records.list_ready_embeddings(
        scope="knowledge",
        workspace_id=None,
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=2,
        db=commit_index_db,
    )

    assert [row.chunk_id for row in current] == ["0"]
    assert current[0].vector == pytest.approx([0.5, 0.5])
    assert [row.chunk_id for row in ready] == ["0"]


@pytest.mark.asyncio
async def test_ready_embeddings_require_the_exact_model_identity(commit_index_db):
    records = CommitIndexRepository()
    record = await records.upsert_record(
        repo_ref="knowledge", commit_sha="c" * 40, scope="knowledge",
        kind="memo", content_md="Memo", content_hash="hash",
        operation_id="op-3", db=commit_index_db,
    )
    await records.replace_embeddings(
        record.id,
        content_hash="hash",
        chunks=[{"chunk_id": "0", "chunk_text_hash": "t0", "vector": [1.0]}],
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=1,
        db=commit_index_db,
    )

    mismatched = await records.list_ready_embeddings(
        scope="knowledge",
        workspace_id=None,
        model_id="baai/bge-m3",
        model_version="2",
        dimensions=1,
        db=commit_index_db,
    )
    foreign_workspace = await records.list_ready_embeddings(
        scope="workspace",
        workspace_id=7,
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=1,
        db=commit_index_db,
    )

    assert mismatched == []
    assert foreign_workspace == []


@pytest.mark.asyncio
async def test_commit_excerpt_excludes_the_frontmatter(commit_index_db):
    records = CommitIndexRepository()
    content = (
        "---\n"
        "type: reports\n"
        "title: Informe de cierre\n"
        "---\n"
        "El cuerpo describe el cambio aplicado.\n"
    )
    record = await records.upsert_record(
        repo_ref="knowledge", commit_sha="d" * 40, scope="knowledge",
        kind="memo", content_md=content, content_hash="hash",
        operation_id="op-4", db=commit_index_db,
    )
    await records.replace_embeddings(
        record.id,
        content_hash="hash",
        chunks=[{"chunk_id": "0", "chunk_text_hash": "t0", "vector": [1.0]}],
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=1,
        db=commit_index_db,
    )
    search = CommitIndexSearchRepository()
    search.CommitIndexRepository = records

    hits = await search.search_similar(
        query_vector=[1.0],
        scope="knowledge",
        repo_ref="knowledge",
        workspace_id=None,
        model_id="baai/bge-m3",
        model_version="1",
        dimensions=1,
        db=commit_index_db,
    )

    assert [hit.source_kind for hit in hits] == ["commit_memo"]
    assert hits[0].excerpt.strip() == "El cuerpo describe el cambio aplicado."
    assert "type:" not in hits[0].excerpt
    assert "title:" not in hits[0].excerpt
