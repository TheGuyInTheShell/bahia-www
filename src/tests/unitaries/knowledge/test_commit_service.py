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
from src.modules.knowledge.commit.services import (
    PROMOTABLE_TYPES,
    KnowledgeCommitService,
)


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


class TestPrepare:
    @pytest.mark.asyncio
    async def test_prepare_normalizes_and_resolves_the_destination(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.return_value = (
            CommitNormalization(
                content=DECISION,
                model="vendor/normalizer",
                applied=True,
            ),
            None,
        )

        result, error = await service.prepare("texto del chat", db=None)

        assert error is None
        assert result.status == "ready"
        assert result.area == "sistemas"
        assert result.content == DECISION
        assert result.normalized is True
        assert result.model == "vendor/normalizer"
        assert (
            service.CommitNormalizerService.normalize.await_args.kwargs[
                "allowed_types"
            ]
            == PROMOTABLE_TYPES
        )

    @pytest.mark.asyncio
    async def test_prepare_returns_candidates_and_writes_nothing_without_an_area(
        self, tmp_path
    ):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        content = (
            "---\ntype: decision\ntitle: Reuniones internas\n"
            "description: Notas sobre personas y oficinas.\n---\n\n"
            "# Reuniones internas\n\n"
            "Notas sobre personas, oficinas y reuniones internas.\n"
        )
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.return_value = (
            CommitNormalization(content=content, model="vendor/normalizer", applied=True),
            None,
        )
        head = git.head_commit()

        result, error = await service.prepare(content, db=None)

        assert error is None
        assert result.status == "unknown_area"
        assert result.area == ""
        assert result.candidates
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_keeps_the_document_when_no_model_is_configured(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.return_value = (
            CommitNormalization(content=DECISION, model="", applied=False),
            None,
        )

        result, error = await service.prepare(DECISION, db=None)

        assert error is None
        assert result.normalized is False
        assert result.status == "ready"


    @pytest.mark.asyncio
    async def test_prepare_repairs_an_invalid_document_with_the_reported_issue(
        self, tmp_path
    ):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        invalid = "type: decision\ntitle: A\ndescription: B\n\nCuerpo."
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.side_effect = [
            (CommitNormalization(content=invalid, model="vendor/normalizer", applied=True), None),
            (CommitNormalization(content=DECISION, model="vendor/normalizer", applied=True), None),
        ]

        result, error = await service.prepare("texto del chat", db=None)

        assert error is None
        assert result.status == "ready"
        calls = service.CommitNormalizerService.normalize.await_args_list
        assert len(calls) == 2
        assert calls[1].kwargs["previous"] == invalid
        assert calls[1].kwargs["issues"][0]["code"] == "okf_frontmatter_missing"

    @pytest.mark.asyncio
    async def test_prepare_stops_after_three_attempts_and_writes_nothing(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.return_value = (
            CommitNormalization(content="# Sin frontmatter\n", model="vendor/normalizer", applied=True),
            None,
        )
        head = git.head_commit()

        _result, error = await service.prepare("texto del chat", db=None)

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert error.details["attempts"] == 3
        assert error.details["validation_errors"][0]["code"] == "okf_frontmatter_missing"
        assert service.CommitNormalizerService.normalize.await_count == 3
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_does_not_repair_a_non_promotable_type(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        note = DECISION.replace("type: decision", "type: note")
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.return_value = (
            CommitNormalization(content=note, model="vendor/normalizer", applied=True),
            None,
        )

        _result, error = await service.prepare(note, db=None)

        assert error is not None
        assert error.code == "CATEGORY_NOT_PROMOTABLE"
        assert service.CommitNormalizerService.normalize.await_count == 1

    @pytest.mark.asyncio
    async def test_prepare_rejects_a_repair_that_loses_the_content(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        body = "El índice vectorial se guarda en SQLite y se reconstruye desde Git."
        broken = (
            "---\ntype: decision\ntitle: Almacén vectorial local\n---\n\n"
            f"# Almacén vectorial local\n\n{body}\n"
        )
        truncated = "---\ntype: decision\ntitle: Almacén vectorial local\ndescription: Resumen.\n---\n"
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.side_effect = [
            (CommitNormalization(content=broken, model="vendor/normalizer", applied=True), None),
            (CommitNormalization(content=truncated, model="vendor/normalizer", applied=True), None),
        ]
        head = git.head_commit()

        _result, error = await service.prepare("texto del chat", db=None)

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert error.details["validation_errors"][0]["code"] == "okf_content_lost"
        assert service.CommitNormalizerService.normalize.await_count == 2
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_tells_the_repair_which_types_it_may_use(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.side_effect = [
            (
                CommitNormalization(
                    content="---\ntype: analysis\ntitle: A\ndescription: B\n---\n\nCuerpo.",
                    model="vendor/normalizer",
                    applied=True,
                ),
                None,
            ),
            (
                CommitNormalization(content=DECISION, model="vendor/normalizer", applied=True),
                None,
            ),
        ]

        result, error = await service.prepare("texto del chat", db=None)

        assert error is None
        assert result.status == "ready"
        allowed = service.CommitNormalizerService.normalize.await_args.kwargs["allowed_types"]
        assert "decision" in allowed
        assert "note" not in allowed

    @pytest.mark.asyncio
    async def test_prepare_without_a_model_reports_the_invalid_document(self, tmp_path):
        from unittest.mock import AsyncMock

        from src.modules.ai.normalizer.services import CommitNormalization

        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        service.CommitNormalizerService = AsyncMock()
        service.CommitNormalizerService.normalize.return_value = (
            CommitNormalization(content="# Sin frontmatter\n", model="", applied=False),
            None,
        )

        _result, error = await service.prepare("# Sin frontmatter\n", db=None)

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert error.details["attempts"] == 1
        assert service.CommitNormalizerService.normalize.await_count == 1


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
