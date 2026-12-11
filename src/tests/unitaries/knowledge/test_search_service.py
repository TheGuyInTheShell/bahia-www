from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import Table

from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.knowledge.search.guided import ResearchAction, ResearchPlan
from src.modules.knowledge.search.services import KnowledgeSearchService, select_single_hit


class _InstructionPlanner:
    """Plan determinista para probar la orquestación, no la planificación."""

    async def plan(self, input):
        if input.memory:
            return ResearchPlan()
        actions = tuple(
            ResearchAction(destination.id, input.instruction)
            for destination in sorted(input.destinations, key=lambda item: item.id)[
                : max(1, input.remaining_budget)
            ]
        )
        return ResearchPlan(actions=actions)


class _ClarificationPlanner:
    async def plan(self, input):
        return ResearchPlan(
            clarification="Which knowledge area would you like to research?"
        )


def _destination(category: str, area: str):
    from src.modules.ai.providers.contracts import AuthorizedDestination

    return AuthorizedDestination(
        id=f"knowledge:{category}:{area}",
        scope="knowledge",
        repo_ref="knowledge-test",
        workspace_id=None,
        category=category,
        area=area,
        description=f"{category} de {area}",
    )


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
        assert result is not None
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

        assert error is None
        assert result is not None
        hits = result.hits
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

        assert error is None
        assert result is not None
        hits = result.hits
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

        assert error is None
        assert result is not None
        hits = result.hits
        assert hits == []

    @pytest.mark.asyncio
    async def test_get_reads_a_document_from_a_search_reference_and_a_line_block(
        self, tmp_path
    ):
        git = GitService(
            tmp_path / "repos" / "knowledge", repo_id="knowledge"
        )
        git.ensure_repository()
        content = "---\ntype: definition\ntitle: RAG\ndescription: Retrieval\n---\n\nLine one.\nLine two.\n"
        git.write_atomic("definitions/systems/rag.md", content)
        git.commit(
            ["definitions/systems/rag.md"],
            "Add RAG definition",
            CommitContext(user_id=1, user_label="Test", operation_id="seed"),
        )
        service = KnowledgeSearchService(
            locator=RepositoryLocator(
                root=tmp_path / "repos", knowledge_ref="knowledge"
            )
        )
        search, search_error = await service.search("Line one")
        assert search_error is None and search is not None
        reference = search.hits[0].reference

        from src.modules.documents.search.schemas import KnowledgeGetRequest

        result, error = await service.get(
            [
                KnowledgeGetRequest(reference=reference),
                KnowledgeGetRequest(reference=reference, start_line=7, end_line=8),
            ]
        )

        assert error is None and result is not None
        assert result[0].status == "ok"
        assert result[0].content == content
        assert result[1].content == "Line one.\nLine two.\n"
        assert (result[1].start_line, result[1].end_line) == (7, 8)

    @pytest.mark.asyncio
    async def test_get_rejects_non_search_paths_and_stale_references(self, tmp_path):
        from src.modules.documents.search.schemas import KnowledgeGetRequest
        from src.modules.documents.search.services import stable_reference

        git = GitService(
            tmp_path / "repos" / "knowledge", repo_id="knowledge"
        )
        git.ensure_repository()
        path = "definitions/systems/rag.md"
        git.write_atomic(path, "# Old version\n")
        git.commit(
            [path],
            "Add old version",
            CommitContext(user_id=1, user_label="Test", operation_id="seed"),
        )
        stale = stable_reference(path, git.content_hash(path))
        git.write_atomic(path, "# Changed version\n")
        git.commit(
            [path],
            "Change version",
            CommitContext(user_id=1, user_label="Test", operation_id="update"),
        )
        service = KnowledgeSearchService(
            locator=RepositoryLocator(
                root=tmp_path / "repos", knowledge_ref="knowledge"
            )
        )

        result, error = await service.get(
            [
                KnowledgeGetRequest(reference=stale),
                KnowledgeGetRequest(reference="../../secrets.md@0123456789ab"),
                KnowledgeGetRequest(reference="commit:deadbeef"),
            ]
        )

        assert error is None and result is not None
        assert [item.status for item in result] == [
            "stale",
            "not_found",
            "not_found",
        ]

    @pytest.mark.asyncio
    async def test_get_rechecks_current_area_access(self, tmp_path):
        from src.modules.documents.search.schemas import KnowledgeGetRequest

        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        path = "definitions/systems/rag.md"
        git.write_atomic(path, "# RAG\n")
        git.commit(
            [path],
            "Add RAG definition",
            CommitContext(user_id=1, user_label="Test", operation_id="seed"),
        )
        service = KnowledgeSearchService(
            locator=RepositoryLocator(
                root=tmp_path / "repos", knowledge_ref="knowledge"
            )
        )
        reference = f"{path}@{git.content_hash(path)[:12]}"

        result, error = await service.get(
            [KnowledgeGetRequest(reference=reference)],
            allowed_areas={("reports", "sales")},
        )

        assert error is None and result is not None
        assert result[0].status == "not_found"
        assert result[0].content == ""


class TestGuidedSearchModes:
    """Cada modo consume el presupuesto configurado en AI Options."""

    def _destinations(self):
        from src.modules.ai.providers.contracts import AuthorizedDestination

        return [
            AuthorizedDestination(
                id=f"knowledge:{category}:sistemas",
                scope="knowledge",
                repo_ref="knowledge",
                workspace_id=None,
                category=category,
                area="sistemas",
                description="documents vectoriales y conocimiento del dominio",
            )
            for category in ("definitions", "workflows", "decisions")
        ]

    def _configuration(self, **overrides):
        from src.modules.ai.configuration import OpenRouterSettings

        class FakeAIConfiguration:
            async def get_openrouter_settings(self, db=None, cache=None):
                return OpenRouterSettings(**overrides), None

        return FakeAIConfiguration()

    def _catalog(self, destinations):
        async def catalog(area, db):
            if area:
                return [d for d in destinations if d.area == area]
            return list(destinations)

        return catalog

    def _inner_search_spy(self):
        from src.modules.documents.search.schemas import KnowledgeSearchResultSet

        class InnerSearchSpy:
            def __init__(self):
                self.calls = []

            async def search(self, query, area=None, limit=10, db=None, category=None):
                self.calls.append({"query": query, "area": area, "limit": limit, "category": category})
                return (
                    KnowledgeSearchResultSet(hits=[], retrieval="semantic"),
                    None,
                )

        return InnerSearchSpy()

    def _service(self, tmp_path, destinations, planner=None, **budgets):
        return KnowledgeSearchService(
            locator=RepositoryLocator(
                root=tmp_path / "repos", knowledge_ref="knowledge"
            ),
            configuration_service=self._configuration(**budgets),
            catalog=self._catalog(destinations),
            planner=planner or _InstructionPlanner(),
        )

    @pytest.mark.asyncio
    async def test_search_mode_spends_the_configured_search_budget(self, tmp_path):
        destinations = self._destinations()
        spy = self._inner_search_spy()
        service = self._service(tmp_path, destinations, search_budget=2)
        service.search = spy.search

        result, error = await service.guided_search("search", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert len(spy.calls) == 2
        assert all(call["query"] == "vectoriales" for call in spy.calls)
        assert result.termination == "budget_exhausted"
        assert result.partial_coverage is True

    @pytest.mark.asyncio
    async def test_search_one_mode_spends_the_configured_search_one_budget(self, tmp_path):
        destinations = self._destinations()
        spy = self._inner_search_spy()
        service = self._service(tmp_path, destinations, search_one_budget=1)
        service.search = spy.search

        result, error = await service.guided_search("search:one", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert len(spy.calls) == 1
        assert result.termination == "budget_exhausted"
        assert result.partial_coverage is True

    @pytest.mark.asyncio
    async def test_guided_search_only_plans_over_assigned_category_area(
        self, tmp_path
    ):
        destinations = [
            _destination("definitions", "sistemas"),
            _destination("reports", "ventas"),
        ]
        spy = self._inner_search_spy()
        service = self._service(tmp_path, destinations, search_budget=1)
        service.search = spy.search

        result, error = await service.guided_search(
            "search",
            "trimestre",
            db=None,
            allowed_areas={("reports", "ventas")},
        )

        assert error is None and result is not None
        assert spy.calls == [
            {
                "query": "trimestre",
                "area": "ventas",
                "limit": 10,
                "category": "reports",
            }
        ]

    @pytest.mark.asyncio
    async def test_guided_search_with_no_area_grants_does_not_plan(self, tmp_path):
        spy = self._inner_search_spy()
        service = self._service(
            tmp_path, self._destinations(), search_budget=2
        )
        service.search = spy.search

        result, error = await service.guided_search(
            "search",
            "vectoriales",
            db=None,
            allowed_areas=set(),
        )

        assert error is None and result is not None
        assert result.hits == []
        assert spy.calls == []

    @pytest.mark.asyncio
    async def test_search_with_a_zero_research_budget_performs_no_search(self, tmp_path):
        destinations = self._destinations()
        spy = self._inner_search_spy()
        service = self._service(tmp_path, destinations, search_budget=0)
        service.search = spy.search

        result, error = await service.guided_search("search", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert spy.calls == []
        assert result.hits == []
        assert result.termination == "budget_exhausted"
        assert result.partial_coverage is True

    @pytest.mark.asyncio
    async def test_guided_search_completes_when_the_planner_is_satisfied(self, tmp_path):
        from src.modules.knowledge.search.guided import (
            ResearchAction,
            ResearchPlan,
        )

        destinations = self._destinations()
        spy = self._inner_search_spy()

        class SatisfiedPlanner:
            def __init__(self):
                self.calls = 0

            async def plan(self, input):
                self.calls += 1
                if self.calls == 1:
                    return ResearchPlan(
                        actions=(ResearchAction(input.destinations[0].id, "vectoriales"),)
                    )
                return ResearchPlan()

        service = KnowledgeSearchService(
            locator=RepositoryLocator(
                root=tmp_path / "repos", knowledge_ref="knowledge"
            ),
            configuration_service=self._configuration(search_budget=2),
            catalog=self._catalog(destinations),
            planner=SatisfiedPlanner(),
        )
        service.search = spy.search

        result, error = await service.guided_search("search", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert len(spy.calls) == 1
        assert result.termination == "completed"
        assert result.partial_coverage is False

    @pytest.mark.asyncio
    async def test_guided_search_surfaces_the_planner_clarification(self, tmp_path):
        destinations = self._destinations()
        spy = self._inner_search_spy()
        service = self._service(
            tmp_path,
            destinations,
            planner=_ClarificationPlanner(),
            search_budget=2,
        )
        service.search = spy.search

        result, error = await service.guided_search("search", "zzelqvist", db=None)

        assert error is None
        assert result is not None
        assert spy.calls == []
        assert result.hits == []
        assert result.clarification
        assert result.termination == "clarification"

    @pytest.mark.asyncio
    async def test_explicit_area_restricts_destinations_to_that_area(self, tmp_path):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        for area in ("sistemas", "ventas"):
            git.write_atomic(
                f"definitions/{area}/index.md",
                f"---\ntype: definition\ntitle: {area}\n"
                f'description: "documents vectoriales del área"\n---\n\n# {area}\n\n'
                "Área para documentos vectoriales.\n",
            )
            git.commit(
                [f"definitions/{area}/index.md"],
                f"Seed {area}",
                CommitContext(user_id=1, user_label="Test", operation_id="seed"),
            )
        spy = self._inner_search_spy()
        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
            configuration_service=self._configuration(search_budget=2),
            planner=_InstructionPlanner(),
        )
        service.search = spy.search

        result, error = await service.guided_search(
            "search", "vectoriales", area="sistemas", db=None
        )

        assert error is None
        assert result is not None
        assert spy.calls
        assert {call["area"] for call in spy.calls} == {"sistemas"}

    @pytest.mark.asyncio
    async def test_guided_search_scopes_searches_by_destination_category(self, tmp_path):
        destinations = self._destinations()
        spy = self._inner_search_spy()
        service = self._service(tmp_path, destinations, search_budget=2)
        service.search = spy.search

        result, error = await service.guided_search("search", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert len(spy.calls) == 2
        assert {call["category"] for call in spy.calls} == {"decisions", "definitions"}

    @pytest.mark.asyncio
    async def test_destinations_resolve_through_the_shared_catalog_resolver(
        self, tmp_path, monkeypatch
    ):
        destinations = self._destinations()

        async def fake_resolve_destinations(area=None, db=None, catalog=None, fallback=None):
            return list(destinations)

        monkeypatch.setattr(
            "src.modules.knowledge.search.services.resolve_destinations",
            fake_resolve_destinations,
        )
        service = self._service(tmp_path, destinations)

        resolved = await service.destinations("sistemas")

        assert resolved == destinations

    @pytest.mark.asyncio
    async def test_git_derived_catalog_spans_every_area(self, tmp_path):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        for area in ("sistemas", "ventas"):
            git.write_atomic(
                f"definitions/{area}/index.md",
                f"---\ntype: definition\ntitle: {area}\n"
                f'description: "documents vectoriales del área"\n---\n\n# {area}\n\n'
                "Área para documentos vectoriales.\n",
            )
            git.commit(
                [f"definitions/{area}/index.md"],
                f"Seed {area}",
                CommitContext(user_id=1, user_label="Test", operation_id="seed"),
            )
        spy = self._inner_search_spy()
        service = KnowledgeSearchService(
            locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
            configuration_service=self._configuration(search_budget=2),
            planner=_InstructionPlanner(),
        )
        service.search = spy.search

        result, error = await service.guided_search("search", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert {call["area"] for call in spy.calls} == {"sistemas", "ventas"}

    @pytest.mark.asyncio
    async def test_guided_search_reports_the_inner_retrieval(self, tmp_path):
        from src.modules.documents.search.schemas import KnowledgeSearchResultSet

        destinations = self._destinations()

        class LexicalSpy:
            def __init__(self):
                self.calls = 0

            async def search(self, query, area=None, limit=10, db=None, category=None):
                self.calls += 1
                return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None

        spy = LexicalSpy()
        service = self._service(tmp_path, destinations, search_budget=1)
        service.search = spy.search

        result, error = await service.guided_search("search", "vectoriales", db=None)

        assert error is None
        assert result is not None
        assert result.retrieval == "lexical"


class TestCommitIndexCategoryScope:
    """La pata memo/diff respeta la categoría de la búsqueda guiada."""

    class _Embeddings:
        def __init__(self):
            self.kwargs = None

        async def list_ready_chunks(self, **kwargs):
            self.kwargs = kwargs
            return []

    class _CommitSearch:
        def __init__(self):
            from src.modules.documents.search.schemas import SearchHit

            self.kwargs = None
            self._hits = {
                "definitions": SearchHit(
                    reference="commit:definitions:sistemas",
                    path="commit:definitions:sistemas",
                    commit="a" * 40,
                    excerpt="definitions memo",
                    score=0.9,
                    source_kind="commit_memo",
                ),
                "reports": SearchHit(
                    reference="commit:reports:sistemas",
                    path="commit:reports:sistemas",
                    commit="b" * 40,
                    excerpt="reports memo",
                    score=0.8,
                    source_kind="commit_memo",
                ),
            }

        async def search_similar(self, query_vector, **kwargs):
            self.kwargs = kwargs
            category = kwargs.get("category")
            if category is None:
                return list(self._hits.values())
            hit = self._hits.get(category)
            return [hit] if hit is not None else []

    def _service(self, tmp_path):
        from src.modules.ai.embedding.services import LocalEmbeddingProvider

        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        service = KnowledgeSearchService(
            locator=RepositoryLocator(
                root=tmp_path / "repos", knowledge_ref="knowledge"
            ),
            provider=LocalEmbeddingProvider(dimensions=2),
        )
        from src.modules.documents.commit_index.search_repository import (
            CommitIndexSearchRepository,
        )
        from src.modules.knowledge.embedding.repository import (
            KnowledgeEmbeddingRepository,
        )

        embeddings = self._Embeddings()
        commits = self._CommitSearch()
        service.KnowledgeEmbeddingRepository = cast(
            KnowledgeEmbeddingRepository, embeddings
        )
        service.CommitIndexSearchRepository = cast(
            CommitIndexSearchRepository, commits
        )
        return service, embeddings, commits

    @pytest.mark.asyncio
    async def test_category_scope_excludes_other_categories_commit_hits(
        self, tmp_path
    ):
        service, embeddings, commits = self._service(tmp_path)

        result, error = await service.search(
            "vectorial",
            area="sistemas",
            category="definitions",
            db=object(),
        )

        assert error is None
        assert result is not None
        assert [hit.path for hit in result.hits] == [
            "commit:definitions:sistemas"
        ]
        assert embeddings.kwargs["category"] == "definitions"
        assert commits.kwargs["category"] == "definitions"

    @pytest.mark.asyncio
    async def test_no_category_keeps_the_whole_corpus_commit_hits(self, tmp_path):
        service, embeddings, commits = self._service(tmp_path)

        result, error = await service.search(
            "vectorial",
            area="sistemas",
            category=None,
            db=object(),
        )

        assert error is None
        assert result is not None
        assert {hit.path for hit in result.hits} == {
            "commit:definitions:sistemas",
            "commit:reports:sistemas",
        }
        assert embeddings.kwargs["category"] is None
        assert commits.kwargs["category"] is None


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
            await connection.run_sync(cast(Table, table).create)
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
    assert result is not None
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
    assert result is not None
    assert result.retrieval == "semantic"
    assert {hit.source_kind for hit in result.hits} >= {
        "document", "commit_memo", "commit_diff"
    }


@pytest.mark.asyncio
async def test_semantic_search_keeps_lexical_matches(tmp_path, knowledge_db):
    git = _git(tmp_path / "repos" / "knowledge")
    # documento sin chunks vectoriales, con el término exacto en el cuerpo
    git.write_atomic("definitions/tests/documento.md", "Documento de prueba del sistema.\n")
    # Vector deliberadamente no alineado con la consulta: su coseno queda por
    # debajo de 1.0, así la coincidencia léxica supera al registro de commit.
    await _seed_commit(knowledge_db, "memo", vector=(0.6, 0.8))
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        provider=FakeEmbeddingProvider(),
    )

    result, error = await service.search("documento de prueba", db=knowledge_db)

    assert error is None
    assert result is not None
    assert result.retrieval == "semantic"
    assert any(hit.path == "definitions/tests/documento.md" for hit in result.hits)
    assert result.hits[0].path == "definitions/tests/documento.md"


@pytest.mark.asyncio
async def test_search_trace_records_the_fusion_breakdown(
    tmp_path, knowledge_db, monkeypatch
):
    import uuid

    from core.config.settings import settings
    from core.lib.debug import session_trace

    published: list[dict] = []
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    monkeypatch.setattr(session_trace, "_publish", published.append)
    git = _git(tmp_path / "repos" / "knowledge")
    git.write_atomic("definitions/tests/documento.md", "Documento de prueba del sistema.\n")
    await _seed_commit(knowledge_db, "memo")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        provider=FakeEmbeddingProvider(),
    )

    token = session_trace.bind_test_trace(1, str(uuid.uuid4()))
    try:
        result, error = await service.search("documento de prueba", db=knowledge_db)
    finally:
        session_trace.reset_test_trace(token)

    assert error is None
    assert result is not None
    event = next(
        item["data"]["data"]
        for item in published
        if item["data"]["event"] == "knowledge.search.fusion"
    )
    assert event["retrieval"] == "semantic"
    assert event["lexical"] == 1
    assert event["semantic"] == 0
    assert event["commits"] == 1
    assert event["merged"] == len(result.hits) == 2


@pytest.mark.asyncio
async def test_lexical_trace_zeroes_the_paths_that_did_not_run(
    tmp_path, monkeypatch
):
    import uuid

    from core.config.settings import settings
    from core.lib.debug import session_trace

    published: list[dict] = []
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(session_trace, "_publish", published.append)
    _git(tmp_path / "repos" / "knowledge")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
    )

    token = session_trace.bind_test_trace(1, str(uuid.uuid4()))
    try:
        result, error = await service.search("train expense")
    finally:
        session_trace.reset_test_trace(token)

    assert error is None
    assert result is not None
    event = next(
        item["data"]["data"]
        for item in published
        if item["data"]["event"] == "knowledge.search.fusion"
    )
    assert event == {
        "query": "train expense",
        "retrieval": "lexical",
        "lexical": 1,
        "semantic": 0,
        "commits": 0,
        "merged": len(result.hits),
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
    assert result is not None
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
    assert result is not None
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


@pytest.mark.asyncio
async def test_explicit_lexical_search_and_read_stay_in_the_authorized_area(
    tmp_path,
):
    git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
    git.ensure_repository()
    git.write_atomic(
        "definitions/sistemas/rag.md",
        "---\ntype: definition\ntitle: RAG\ndescription: Retrieval\n---\n\n"
        "Los embeddings indexan el corpus.\n",
    )
    git.write_atomic(
        "decisions/sistemas/rag.md",
        "---\ntype: decision\ntitle: RAG\ndescription: Decision\n---\n\n"
        "Los embeddings se guardan en SQLite.\n",
    )
    git.commit(
        ["definitions/sistemas/rag.md", "decisions/sistemas/rag.md"],
        "Seed",
        CommitContext(user_id=1, user_label="Test", operation_id="seed"),
    )
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")
    )

    payload, error = await service.lexical_search(
        "embeddings", area="sistemas", category="definitions"
    )

    assert error is None
    assert payload is not None
    assert [hit.path for hit in payload.hits] == ["definitions/sistemas/rag.md"]
    assert "embeddings" in service.read_content("definitions/sistemas/rag.md")


async def test_lexical_sweep_covers_every_authorized_category(tmp_path):
    git = _git(tmp_path / "repos" / "knowledge")
    git.write_atomic("definitions/tests/documento.md", "Documento de prueba del sistema.\n")
    git.write_atomic("artifacts/tests/otro.md", "Otro contenido.\n")
    service = KnowledgeSearchService(
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
    )
    destinations = (
        _destination("artifacts", "tests"),
        _destination("definitions", "tests"),
    )

    result, error = await service.lexical_sweep("documento de prueba", destinations)

    assert error is None
    assert result is not None
    assert [hit.path for hit in result.hits] == ["definitions/tests/documento.md"]
