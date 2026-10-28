from pathlib import Path

import pytest

from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.knowledge.search.services import KnowledgeSearchService
from src.modules.ai.providers.contracts import SynthesisResult


def _git(root: Path) -> GitService:
    git = GitService(root, repo_id="knowledge-test")
    git.ensure_repository()
    git.write_atomic("policies/travel.md", "# Travel policy\nEmployees may expense train tickets.\n")
    git.commit(
        ["policies/travel.md"],
        "Add travel policy",
        CommitContext(user_id=1, user_label="Test", operation_id="seed"),
    )
    return git


class TestKnowledgeSearchService:
    def test_single_result_requires_a_clear_relevance_winner(self):
        from src.modules.documents.search.schemas import SearchHit
        from src.modules.knowledge.search.services import select_single_hit

        strong = SearchHit("a", "a.md", "c1", "a", 0.9)
        weak = SearchHit("b", "b.md", "c2", "b", 0.4)
        close = SearchHit("c", "c.md", "c3", "c", 0.86)

        assert select_single_hit([strong, weak]) == ([strong], False)
        assert select_single_hit([strong, close]) == ([strong, close], True)
        assert select_single_hit([weak]) == ([weak], True)

    @pytest.mark.asyncio
    async def test_searches_global_corpus_with_traceable_sources(self, tmp_path):
        _git(tmp_path / "repos" / "knowledge")
        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
        )

        result, error = await service.search("train expense")

        assert error is None
        hits = result.hits
        assert len(hits) == 1
        assert hits[0].path == "policies/travel.md"
        assert hits[0].commit
        assert hits[0].reference

    @pytest.mark.asyncio
    async def test_search_by_area_spans_every_category(self, tmp_path):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        documents = {
            "definitions/sistemas/rag.md": (
                "---\ntype: definition\ntitle: RAG\ndescription: Recuperación\n---\n\n"
                "La recuperación vectorial usa embeddings.\n"
            ),
            "workflows/sistemas/deploy.md": (
                "---\ntype: workflow\ntitle: Despliegue\ndescription: Flujo\n---\n\n"
                "El despliegue vectorial se valida antes de publicar.\n"
            ),
            "reports/ventas/quarter.md": (
                "---\ntype: report\ntitle: Trimestre\ndescription: Ventas\n---\n\n"
                "El informe comercial resume las ventas del trimestre.\n"
            ),
        }
        for path, content in documents.items():
            git.write_atomic(path, content)
            git.commit(
                [path],
                f"Documenta {path}",
                CommitContext(user_id=1, user_label="Test", operation_id="seed"),
            )

        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
        )

        result, error = await service.search("vectorial", area="sistemas")
        hits = result.hits

        assert error is None
        assert {hit.path for hit in hits} == {
            "definitions/sistemas/rag.md",
            "workflows/sistemas/deploy.md",
        }

    @pytest.mark.asyncio
    async def test_search_without_area_spans_every_category(self, tmp_path):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        for path in (
            "definitions/sistemas/rag.md",
            "reports/ventas/quarter.md",
        ):
            git.write_atomic(path, f"# {path}\n\nvectorial\n")
            git.commit(
                [path],
                f"Documenta {path}",
                CommitContext(user_id=1, user_label="Test", operation_id="seed"),
            )

        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
        )

        result, error = await service.search("vectorial")
        hits = result.hits

        assert error is None
        assert {hit.path for hit in hits} == {
            "definitions/sistemas/rag.md",
            "reports/ventas/quarter.md",
        }

    @pytest.mark.asyncio
    async def test_empty_query_returns_no_results(self, tmp_path):
        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
        )

        result, error = await service.search("  ")
        hits = result.hits

        assert error is None
        assert hits == []

    @pytest.mark.asyncio
    async def test_find_synthesizes_only_retrieved_sources(self, tmp_path):
        _git(tmp_path / "repos" / "knowledge")
        synthesis = _SynthesisSpy()
        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
            synthesis_provider=synthesis,
        )

        result, error = await service.find("train expense")

        assert error is None
        assert result is not None
        assert result.synthesis.text == f"<result>{synthesis.received.context[0].reference}</result> Covered."
        assert synthesis.received.context[0].path == "policies/travel.md"
        assert synthesis.received.context[0].reference


class _SynthesisSpy:
    received = None

    async def generate(self, input):
        self.received = input
        return SynthesisResult(
            text=f"<result>{input.context[0].reference}</result> Covered.",
            citations=(input.context[0].reference,),
            model="test",
            language="en",
        )




# --- Recuperación semántica -------------------------------------------------


class FakeEmbeddingProvider:
    """Provider determinista: cualquier texto se proyecta a (1, 0)."""

    model_id = "test/model"
    model_version = "1"
    dimensions = 2

    def __init__(self):
        self.embedded: list[str] = []

    def chunk(self, text: str, content_hash: str):
        parts = [text[index : index + 200] for index in range(0, len(text), 200)] or [""]
        return [(f"{content_hash[:8]}-{index}", part) for index, part in enumerate(parts)]

    async def embed(self, input):
        from src.modules.ai.providers.contracts import Vector, text_hash

        self.embedded.extend(input.texts)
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


@pytest.fixture
async def knowledge_db():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from src.modules.documents.commit_index.models import (
        CommitIndexEmbedding,
        CommitIndexRecord,
    )
    from src.modules.knowledge.document.models import KnowledgeDocumentRef
    from src.modules.knowledge.embedding.models import KnowledgeEmbedding

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for table in (
            CommitIndexRecord.__table__,
            CommitIndexEmbedding.__table__,
            KnowledgeDocumentRef.__table__,
            KnowledgeEmbedding.__table__,
        ):
            await connection.run_sync(table.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as db:
        yield db
    await engine.dispose()


async def _seed_commit(db, kind: str, vector=(1.0, 0.0), status: str = "ready"):
    from src.modules.documents.commit_index.repository import CommitIndexRepository

    records = CommitIndexRepository()
    record = await records.upsert_record(
        repo_ref="knowledge", commit_sha="a" * 40, scope="knowledge",
        kind=kind, content_md=f"kind: {kind}\nareas: [\"sistemas\"]\n", content_hash="hash",
        operation_id="op-1", index_status=status, db=db,
    )
    if status == "ready":
        await records.replace_embeddings(
            record.id, content_hash="hash",
            chunks=[{"chunk_id": "0", "chunk_text_hash": "t0", "vector": list(vector)}],
            model_id="test/model", model_version="1", dimensions=2, db=db,
        )
    return record


@pytest.mark.asyncio
async def test_semantic_search_returns_commit_diff_sources(tmp_path, knowledge_db):
    git = _git(tmp_path / "repos" / "knowledge")
    record = await _seed_commit(knowledge_db, "diff")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        provider=FakeEmbeddingProvider(),
    )

    result, error = await service.search("índice", db=knowledge_db)

    assert error is None
    assert result.retrieval == "semantic"
    assert any(hit.source_kind == "commit_diff" for hit in result.hits)
    assert f"commit:knowledge:{record.repo_ref}:{record.commit_sha}:diff" in {
        hit.reference for hit in result.hits
    }


@pytest.mark.asyncio
async def test_semantic_search_merges_markdown_and_commit_hits(tmp_path, knowledge_db):
    git = _git(tmp_path / "repos" / "knowledge")
    from src.modules.knowledge.document.repository import KnowledgeDocumentRepository
    from src.modules.knowledge.embedding.repository import KnowledgeEmbeddingRepository

    document = await KnowledgeDocumentRepository().upsert_document_ref(
        path="policies/travel.md", git_repo_id=git.repo_id,
        head_commit=git.head_commit(), content_hash="doc-hash", index_status="ready",
        db=knowledge_db,
    )
    await KnowledgeEmbeddingRepository().replace_for_document(
        document.id, "doc-hash",
        [{"chunk_id": "0", "chunk_text_hash": "t0", "vector": [1.0, 0.0]}],
        "test/model", "1", 2, db=knowledge_db,
    )
    await _seed_commit(knowledge_db, "memo")
    await _seed_commit(knowledge_db, "diff")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        provider=FakeEmbeddingProvider(),
    )

    result, error = await service.search("travel", db=knowledge_db)

    assert error is None
    assert result.retrieval == "semantic"
    assert {hit.source_kind for hit in result.hits} >= {
        "document", "commit_memo", "commit_diff"
    }


@pytest.mark.asyncio
async def test_stale_artifacts_are_not_returned_as_semantic_results(
    tmp_path, knowledge_db
):
    git = _git(tmp_path / "repos" / "knowledge")
    record = await _seed_commit(knowledge_db, "diff", status="stale")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        provider=FakeEmbeddingProvider(),
    )

    result, error = await service.search("índice", db=knowledge_db)

    assert error is None
    assert all(
        hit.source_kind != "commit_diff" for hit in result.hits
    ), f"stale record {record.id} leaked into semantic results"


@pytest.mark.asyncio
async def test_without_provider_search_falls_back_to_lexical(tmp_path, monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    _git(tmp_path / "repos" / "knowledge")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
    )

    result, error = await service.search("train expense")

    assert error is None
    assert result.retrieval == "lexical"
    assert result.hits and all(hit.source_kind == "document" for hit in result.hits)


@pytest.mark.asyncio
async def test_query_and_commit_embeddings_use_the_same_model_identity(
    tmp_path, knowledge_db
):
    _git(tmp_path / "repos" / "knowledge")
    record = await _seed_commit(knowledge_db, "diff")
    provider = FakeEmbeddingProvider()
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        provider=provider,
    )
    from src.modules.documents.commit_index.repository import CommitIndexRepository

    embeddings = await CommitIndexRepository().list_embeddings(record.id, db=knowledge_db)

    await service.search("índice", db=knowledge_db)

    assert provider.embedded
    assert {row.model_id for row in embeddings} == {provider.model_id}
    assert {row.model_version for row in embeddings} == {provider.model_version}
    assert {row.dimensions for row in embeddings} == {provider.dimensions}
