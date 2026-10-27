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

        hits, error = await service.search("train expense")

        assert error is None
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

        hits, error = await service.search("vectorial", area="sistemas")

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

        hits, error = await service.search("vectorial")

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

        hits, error = await service.search("  ")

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
