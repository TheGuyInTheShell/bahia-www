"""Orden del commit de contenido y sus dos índices.

El orden observable es: actualizar Markdown, preparar la reindexación sin
publicarla, confirmar Git, publicar el índice Markdown e indexar memo/diff.
Un fallo de embeddings no revierte el commit; un fallo de Git no deja
vectores preparados.
"""

from typing import cast

import pytest
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.ai.embedding.services import LocalEmbeddingProvider
from src.modules.documents.areas import area_index_content
from src.modules.documents.commit_index.coordinator import (
    CommitCoordinator,
    MarkdownChange,
)
from src.modules.documents.commit_index.models import (
    CommitIndexEmbedding,
    CommitIndexRecord,
)
from src.modules.documents.commit_index.repository import CommitIndexRepository
from src.modules.documents.commit_index.services import CommitIndexService
from src.modules.documents.constants import INDEX_READY, INDEX_STALE
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.index.prepared import PreparedDocumentIndex

DECISION = (
    "---\n"
    "type: decision\n"
    "title: Índice vectorial local\n"
    "description: Decisión sobre el índice vectorial en SQLite.\n"
    "---\n"
    "\n"
    "El índice vectorial se guarda en SQLite y se reconstruye desde Git.\n"
)

CTX = CommitContext(user_id=7, user_label="Test", operation_id="op-1")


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


@pytest.fixture
def knowledge_git(tmp_path):
    service = GitService(tmp_path / "knowledge", repo_id="knowledge")
    service.ensure_repository()
    service.write_atomic(
        "decisions/sistemas/index.md",
        area_index_content("decisions", "Sistemas", "Decisiones de sistemas."),
    )
    service.commit(
        ["decisions/sistemas/index.md"],
        "Create decisions/sistemas",
        CommitContext(user_id=1, user_label="Ana"),
    )
    return service


class RecordingMarkdownIndexer:
    def __init__(self, events, persist_status=INDEX_READY):
        self.events = events
        self.persist_status = persist_status
        self.prepared: list[PreparedDocumentIndex] = []
        self.persisted: list[PreparedDocumentIndex] = []

    async def prepare(self, sources):
        self.events.append("prepare_markdown_index")
        self.prepared = [
            PreparedDocumentIndex(
                path=source.document.path,
                document_id=source.document.id,
                content=source.content,
                content_hash=source.document.content_hash,
                status=INDEX_READY,
                model_id="test/model",
                model_version="1",
                dimensions=8,
            )
            for source in sources
        ]
        return self.prepared

    async def persist(
        self, prepared, *, scope, repo_ref, workspace_id, commit_sha, db
    ):
        self.events.append("persist_markdown_index")
        self.persisted = list(prepared)
        return self.persist_status


class RecordingCommitIndexer:
    def __init__(self, service: CommitIndexService, events):
        self.service = service
        self.events = events

    async def index_commit(
        self, bundle, *, scope, repo_ref, workspace_id, context, db
    ):
        self.events.append("index_commit_memo_and_diff")
        return await self.service.index_commit(
            bundle,
            scope=scope,
            repo_ref=repo_ref,
            workspace_id=workspace_id,
            context=context,
            db=db,
        )


class FailingGitService(GitService):
    def commit(self, *args, **kwargs):
        raise RuntimeError("git commit failed")


@pytest.fixture
def flow(knowledge_git):
    events: list[str] = []
    markdown = RecordingMarkdownIndexer(events)
    service = CommitIndexService(
        provider=LocalEmbeddingProvider(dimensions=8, max_chars=400)
    )
    commit_index = RecordingCommitIndexer(service, events)
    coordinator = CommitCoordinator(
        git=knowledge_git,
        markdown_indexer=markdown,
        commit_indexer=commit_index,
        events=events,
    )
    return coordinator


@pytest.fixture
def records():
    return CommitIndexRepository()


@pytest.mark.asyncio
async def test_commit_flow_orders_document_reindex_before_git_and_commit_index_after(
    tmp_path, commit_index_db, flow, records
):
    result, error = await flow.commit_content(
        scope="knowledge", repo_ref="knowledge", workspace_id=None,
        changes=[MarkdownChange("decisions/sistemas/local.md", DECISION, None)],
        git_message="Commit decision to decisions/sistemas",
        context=CTX,
        db=commit_index_db,
    )

    assert error is None
    assert flow.events == [
        "update_docs",
        "prepare_markdown_index",
        "git_commit",
        "persist_markdown_index",
        "index_commit_memo_and_diff",
    ]
    assert result.document_index_status == "ready"
    assert result.commit_artifact_status == "ready"
    assert {artifact.kind for artifact in result.artifacts} == {"memo", "diff"}
    diff = await records.get_by_commit(
        "knowledge", result.commit_sha, "diff", db=commit_index_db
    )
    assert "diff --git" in diff.content_md
    assert "resource: commit:knowledge:knowledge:" in diff.content_md
    assert "operation_id: op-1" in diff.content_md


@pytest.mark.asyncio
async def test_commit_bundle_memo_comes_from_git_not_a_second_string(
    commit_index_db, flow, records
):
    result, error = await flow.commit_content(
        scope="knowledge", repo_ref="knowledge", workspace_id=None,
        changes=[MarkdownChange("decisions/sistemas/local.md", DECISION, None)],
        git_message="Commit decision to decisions/sistemas",
        context=CTX,
        db=commit_index_db,
    )

    assert error is None
    memo = await records.get_by_commit(
        "knowledge", result.commit_sha, "memo", db=commit_index_db
    )
    assert "Commit decision to decisions/sistemas" in memo.content_md
    assert "Bah-ia-Operation" not in memo.content_md


@pytest.mark.asyncio
async def test_markdown_embedding_failure_keeps_git_commit_and_document_stale(
    knowledge_git, commit_index_db, records
):
    events: list[str] = []
    markdown = RecordingMarkdownIndexer(events, persist_status=INDEX_STALE)
    commit_index = RecordingCommitIndexer(
        CommitIndexService(
            provider=LocalEmbeddingProvider(dimensions=8, max_chars=400)
        ),
        events,
    )
    coordinator = CommitCoordinator(
        git=knowledge_git,
        markdown_indexer=markdown,
        commit_indexer=commit_index,
        events=events,
    )

    result, error = await coordinator.commit_content(
        scope="knowledge", repo_ref="knowledge", workspace_id=None,
        changes=[MarkdownChange("decisions/sistemas/local.md", DECISION, None)],
        git_message="Commit decision to decisions/sistemas",
        context=CTX,
        db=commit_index_db,
    )

    assert error is None
    assert result is not None
    assert knowledge_git.exists("decisions/sistemas/local.md")
    assert result.document_index_status == INDEX_STALE
    assert result.commit_artifact_status == INDEX_READY
    assert {
        artifact.kind
        for artifact in await records.list_by_commit(
            "knowledge", result.commit_sha, db=commit_index_db
        )
    } == {"memo", "diff"}


@pytest.mark.asyncio
async def test_git_failure_discards_prepared_markdown_vectors(
    tmp_path, commit_index_db
):
    failing = FailingGitService(tmp_path / "knowledge", repo_id="knowledge")
    failing.ensure_repository()
    events: list[str] = []
    markdown = RecordingMarkdownIndexer(events)
    commit_index = RecordingCommitIndexer(
        CommitIndexService(
            provider=LocalEmbeddingProvider(dimensions=8, max_chars=400)
        ),
        events,
    )
    coordinator = CommitCoordinator(
        git=failing,
        markdown_indexer=markdown,
        commit_indexer=commit_index,
        events=events,
    )

    result, error = await coordinator.commit_content(
        scope="knowledge", repo_ref="knowledge", workspace_id=None,
        changes=[MarkdownChange("decisions/sistemas/local.md", DECISION, None)],
        git_message="Commit decision to decisions/sistemas",
        context=CTX,
        db=commit_index_db,
    )

    assert result is None
    assert error is not None
    assert markdown.persisted == []
    assert failing.exists("decisions/sistemas/local.md") is False


@pytest.mark.asyncio
async def test_large_diff_is_one_record_with_multiple_embedding_chunks(
    knowledge_git, commit_index_db, records
):
    events: list[str] = []
    markdown = RecordingMarkdownIndexer(events)
    provider = LocalEmbeddingProvider(dimensions=8, max_chars=120)
    commit_index = RecordingCommitIndexer(CommitIndexService(provider=provider), events)
    coordinator = CommitCoordinator(
        git=knowledge_git,
        markdown_indexer=markdown,
        commit_indexer=commit_index,
        events=events,
    )
    long_body = "\n".join(f"línea {index} del informe extenso" for index in range(80))
    content = (
        "---\ntype: report\ntitle: Informe extenso\n"
        "description: Informe con contenido largo.\n---\n\n" + long_body + "\n"
    )

    result, error = await coordinator.commit_content(
        scope="knowledge", repo_ref="knowledge", workspace_id=None,
        changes=[MarkdownChange("decisions/sistemas/largo.md", content, None)],
        git_message="Commit large diff",
        context=CTX,
        db=commit_index_db,
    )

    assert error is None
    assert result is not None
    by_kind = await records.list_by_commit(
        "knowledge", result.commit_sha, db=commit_index_db
    )
    diffs = [row for row in by_kind if row.kind == "diff"]
    embeddings = await records.list_embeddings(diffs[0].id, db=commit_index_db)

    assert len(diffs) == 1
    assert len(embeddings) > 1
    assert {row.record_id for row in embeddings} == {diffs[0].id}


@pytest.mark.asyncio
async def test_workspace_commit_record_keeps_workspace_scope(
    tmp_path, commit_index_db, records
):
    events: list[str] = []
    markdown = RecordingMarkdownIndexer(events)
    service = CommitIndexService(
        provider=LocalEmbeddingProvider(dimensions=8, max_chars=400)
    )
    commit_index = RecordingCommitIndexer(service, events)
    workspace_git = GitService(tmp_path / "equipo", repo_id="workspace/equipo")
    workspace_git.ensure_repository()
    workspace_git.write_atomic(
        "decisions/shared/index.md",
        area_index_content("decisions", "Shared", "Decisiones compartidas."),
    )
    workspace_git.commit(
        ["decisions/shared/index.md"], "Seed", CommitContext(user_id=1, user_label="Ana")
    )
    coordinator = CommitCoordinator(
        git=workspace_git,
        markdown_indexer=markdown,
        commit_indexer=commit_index,
        events=events,
    )

    result, error = await coordinator.commit_content(
        scope="workspace", repo_ref="workspace/equipo", workspace_id=7,
        changes=[MarkdownChange("decisions/shared/local.md", DECISION, None)],
        git_message="Workspace decision",
        context=CTX,
        db=commit_index_db,
    )

    assert error is None
    assert result is not None
    bundle = workspace_git.commit_bundle(result.commit_sha)
    await service.index_commit(
        bundle, scope="knowledge", repo_ref="knowledge",
        workspace_id=None, context=CTX, db=commit_index_db,
    )

    workspace_rows = await records.list_by_commit(
        "workspace/equipo", result.commit_sha, db=commit_index_db
    )
    knowledge_rows = await records.list_by_commit(
        "knowledge", result.commit_sha, db=commit_index_db
    )

    assert {row.scope for row in workspace_rows} == {"workspace"}
    assert {row.workspace_id for row in workspace_rows} == {7}
    assert {row.scope for row in knowledge_rows} == {"knowledge"}
    assert {row.id for row in workspace_rows}.isdisjoint({row.id for row in knowledge_rows})
