"""Commit explícito de contenido a Knowledge.

El chat no elige ruta ni área: envía contenido OKF y el backend resuelve
la categoría por ``type`` y el área por las descripciones de los
``index.md``. Si no hay un área clara, no escribe y devuelve candidatos.
"""

from pathlib import Path

import pytest

from src.modules.documents.areas import area_index_content
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.knowledge.commit.services import KnowledgeCommitService


DECISION = """---
type: decision
title: Almacén vectorial local
description: Decisión sobre el índice vectorial del corpus.
---

# Almacén vectorial local

El índice vectorial se guarda en SQLite y se reconstruye desde Git.
"""


def build_git(tmp_path: Path) -> GitService:
    git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
    git.ensure_repository()
    context = CommitContext(user_id=1, user_label="Test", operation_id="seed")
    for category, area, title, description in (
        (
            "decisions",
            "shared",
            "Decisiones compartidas",
            "Decisiones transversales de la empresa.",
        ),
        (
            "decisions",
            "sistemas",
            "Decisiones de sistemas",
            "Decisiones sobre el índice vectorial, el almacén de vectores y SQLite.",
        ),
    ):
        path = f"{category}/{area}/index.md"
        git.write_atomic(path, area_index_content(category, title, description))
        git.commit([path], f"Área {category}/{area}", context)
    return git


def build_service(git: GitService, tmp_path: Path) -> KnowledgeCommitService:
    return KnowledgeCommitService(
        git=git,
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
    )


class TestCommit:
    @pytest.mark.asyncio
    async def test_commits_into_the_area_that_matches_the_content(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        result, error = await service.commit(
            content=DECISION,
            user_id=7,
            operation_id="op-1",
        )

        assert error is None
        assert result.path == "decisions/sistemas/almacen-vectorial-local.md"
        assert result.commit
        assert git.exists(result.path)
        assert result.reference.startswith(result.path)

    @pytest.mark.asyncio
    async def test_a_repeated_operation_returns_the_same_commit(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        first, error = await service.commit(DECISION, 7, "op-1")
        head = git.head_commit()
        second, second_error = await service.commit(DECISION, 7, "op-1")

        assert error is None
        assert second_error is None
        assert second.commit == first.commit
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_an_unknown_type_is_rejected(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        content = DECISION.replace("type: decision", "type: invented")

        _result, error = await service.commit(content, 7, "op-1")

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_a_job_is_not_promotable(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        content = DECISION.replace("type: decision", "type: job")

        _result, error = await service.commit(content, 7, "op-1")

        assert error is not None
        assert error.code == "CATEGORY_NOT_PROMOTABLE"

    @pytest.mark.asyncio
    async def test_without_a_clear_area_nothing_is_written(self, tmp_path):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        path = "decisions/shared/index.md"
        git.write_atomic(
            path,
            area_index_content(
                "decisions",
                "Decisiones compartidas",
                "Decisiones sobre personas y oficinas.",
            ),
        )
        git.commit(
            [path],
            "Área",
            CommitContext(user_id=1, user_label="Test", operation_id="seed"),
        )
        service = build_service(git, tmp_path)
        head = git.head_commit()

        _result, error = await service.commit(DECISION, 7, "op-1")

        assert error is not None
        assert error.code == "AREA_NOT_FOUND"
        assert git.head_commit() == head
