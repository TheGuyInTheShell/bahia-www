"""Búsqueda semántica del Workspace y aislamiento entre workspaces."""

from typing import cast

import pytest
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.documents.commit_index.models import (
    CommitIndexEmbedding,
    CommitIndexRecord,
)
from src.modules.documents.commit_index.repository import CommitIndexRepository
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.workspaces.authorization.services import AuthorizationService
from src.modules.workspaces.document.models import DocumentRef
from src.modules.workspaces.embedding.models import Embedding
from src.modules.workspaces.embedding.repository import EmbeddingRepository
from src.modules.workspaces.search.services import SearchService


class FakeEmbeddingProvider:
    model_id = "test/model"
    model_version = "1"
    dimensions = 2

    def chunk(self, text: str, content_hash: str):
        return [(f"{content_hash[:8]}-0", text)]

    async def embed(self, input):
        from src.modules.ai.providers.contracts import Vector, text_hash

        return [
            Vector(
                chunk_id=f"{input.content_hash[:8]}-{index}",
                chunk_text_hash=text_hash(text),
                values=(1.0, 0.0),
                model_id=self.model_id,
                model_version=self.model_version,
                dimensions=self.dimensions,
            )
            for index, text in enumerate(input.texts)
        ]

    def validate(self, vectors, expected):
        assert len(vectors) == expected


class FakeAuthorization:
    async def resolve_capabilities(self, workspace_id, user_id, db=None):
        return {"read": True}, None


@pytest.fixture
async def workspace_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for table in (
            CommitIndexRecord.__table__,
            CommitIndexEmbedding.__table__,
            DocumentRef.__table__,
            Embedding.__table__,
        ):
            await connection.run_sync(cast(Table, table).create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as db:
        yield db
    await engine.dispose()


async def _seed_workspace(db, workspace_id: int, path: str, vector=(1.0, 0.0)):
    from src.modules.workspaces.document.repository import DocumentRepository

    document = await DocumentRepository().upsert_document_ref(
        workspace_id=workspace_id,
        path=path,
        git_repo_id=f"workspace/{workspace_id}",
        head_commit="c" * 40,
        content_hash="doc-hash",
        index_status="ready",
        db=db,
    )
    await EmbeddingRepository().replace_for_document(
        document.id,
        "doc-hash",
        [{"chunk_id": "0", "chunk_text_hash": "t0", "vector": list(vector)}],
        "test/model",
        "1",
        2,
        db=db,
    )
    return document


async def _seed_commit(db, workspace_id: int, repo_ref: str, kind: str, vector=(1.0, 0.0)):
    records = CommitIndexRepository()
    record = await records.upsert_record(
        repo_ref=repo_ref,
        commit_sha="a" * 40,
        scope="workspace",
        kind=kind,
        content_md=f'kind: {kind}\nareas: ["sistemas"]\n',
        content_hash="hash",
        operation_id="op-1",
        workspace_id=workspace_id,
        index_status="ready",
        db=db,
    )
    await records.replace_embeddings(
        record.id,
        content_hash="hash",
        chunks=[{"chunk_id": "0", "chunk_text_hash": "t0", "vector": list(vector)}],
        model_id="test/model",
        model_version="1",
        dimensions=2,
        db=db,
    )
    return record


def _build_service(tmp_path, provider):
    service = SearchService(
        provider=provider,
        locator=RepositoryLocator(root=tmp_path / "repos"),
    )
    service.AuthorizationService = cast(AuthorizationService, FakeAuthorization())
    return service


@pytest.mark.asyncio
async def test_workspace_search_isolates_workspace_commit_records(
    tmp_path, workspace_db, monkeypatch
):
    import src.modules.workspaces.search.services as search_module

    async def repo_ref_for(workspace_id):
        return f"workspace/equipo", None

    monkeypatch.setattr(
        "src.modules.workspaces.search.workspace_lookup.resolve_repo_ref",
        repo_ref_for,
    )
    await _seed_workspace(workspace_db, 7, "decisions/sistemas/local.md")
    await _seed_commit(workspace_db, 7, "workspace/equipo", "diff")
    await _seed_commit(workspace_db, 8, "workspace/otro", "diff")

    service = _build_service(tmp_path, FakeEmbeddingProvider())
    result, error = await service.search(
        workspace_id=7, user_id=1, query="índice", db=workspace_db
    )

    assert error is None
    assert result.retrieval == "semantic"
    assert result.hits
    assert {hit.workspace_id for hit in result.hits} == {7}
    assert all(hit.workspace_id != 8 for hit in result.hits)


@pytest.mark.asyncio
async def test_workspace_search_labels_lexical_without_provider(
    tmp_path, workspace_db, monkeypatch
):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

    async def repo_ref_for(workspace_id):
        return "workspace/equipo", None

    monkeypatch.setattr(
        "src.modules.workspaces.search.workspace_lookup.resolve_repo_ref",
        repo_ref_for,
    )
    git_root = tmp_path / "repos" / "equipo"
    git_root.mkdir(parents=True)
    from src.modules.documents.git.services import GitService
    from src.modules.documents.git.schemas import CommitContext

    git = GitService(git_root, repo_id="workspace/equipo")
    git.ensure_repository()
    git.write_atomic("decisions/sistemas/local.md", "# índice\n")
    git.commit(["decisions/sistemas/local.md"], "Seed", CommitContext(user_id=1, user_label="T"))

    service = _build_service(tmp_path, None)
    result, error = await service.search(
        workspace_id=7, user_id=1, query="índice", db=workspace_db
    )

    assert error is None
    assert result.retrieval == "lexical"
    assert result.hits
