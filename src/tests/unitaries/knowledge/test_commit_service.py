"""Commit explícito de contenido a Knowledge.

El chat no elige ruta ni área: envía contenido OKF y JEV clasifica el tipo
y el área sobre los catálogos que arma el backend. Una clasificación de
baja certeza no escribe: devuelve opciones para aclarar el destino.
"""

from pathlib import Path
from typing import cast

import pytest

from src.modules.ai.errors import ProviderUnavailableError
from src.modules.ai.normalizer.services import CommitNormalizerService
from src.modules.ai.providers.contracts import ChoiceClassificationResult
from src.modules.documents.areas import area_index_content
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.knowledge.commit.classifier import KnowledgeCommitClassifier
from src.modules.knowledge.commit.repository import KnowledgeCommitOperationRepository
from src.modules.knowledge.commit.schemas import CommitOperationState
from src.modules.knowledge.commit.services import (
    PROMOTABLE_TYPES,
    KnowledgeCommitService,
)
from src.modules.knowledge.exceptions import ValidationFailedError


DECISION = """---
type: decision
title: Almacén vectorial local
description: Decisión sobre el índice vectorial del corpus.
---

# Almacén vectorial local

El índice vectorial se guarda en SQLite y se reconstruye desde Git.
"""

ARTIFACT = """---
type: artifact
title: Almacén vectorial local
description: Documento sobre el índice vectorial del corpus.
---

# Almacén vectorial local

El índice vectorial se guarda en SQLite y se reconstruye desde Git.
"""


class FakeClassifier:
    """Clasificador de prueba con resultados y llamadas observables."""

    def __init__(
        self,
        *,
        type_choice: str = "decision",
        type_confidence: float = 0.9,
        area_choice: str = "sistemas",
        area_confidence: float = 0.9,
        error: Exception | None = None,
    ) -> None:
        self.type_choice = type_choice
        self.type_confidence = type_confidence
        self.area_choice = area_choice
        self.area_confidence = area_confidence
        self.error = error
        self.type_calls: list[dict] = []
        self.area_calls: list[dict] = []

    async def classify_type(self, content: str, **kwargs):
        self.type_calls.append({"content": content, **kwargs})
        if self.error:
            raise self.error
        return ChoiceClassificationResult(self.type_choice, self.type_confidence)

    async def classify_area(self, content: str, **kwargs):
        self.area_calls.append({"content": content, **kwargs})
        return ChoiceClassificationResult(self.area_choice, self.area_confidence)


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


class PassthroughNormalizer:
    """Normalizador de prueba: sin modelo configurado conserva el documento."""

    async def normalize(self, content: str, **kwargs):
        from src.modules.ai.normalizer.services import CommitNormalization

        return CommitNormalization(content=content, model="", applied=False), None


def build_service(
    git: GitService,
    tmp_path: Path,
    classifier: FakeClassifier | None = None,
) -> KnowledgeCommitService:
    service = KnowledgeCommitService(
        git=git,
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        classifier=cast(KnowledgeCommitClassifier, classifier or FakeClassifier()),
    )
    service.CommitNormalizerService = cast(
        CommitNormalizerService, PassthroughNormalizer()
    )
    return service


def normalized(content: str):
    from unittest.mock import AsyncMock

    from src.modules.ai.normalizer.services import CommitNormalization

    service = AsyncMock()
    service.normalize.return_value = (
        CommitNormalization(content=content, model="vendor/normalizer", applied=True),
        None,
    )
    return service


class TestPrepare:
    @pytest.mark.asyncio
    async def test_prepare_classifies_type_and_area_with_jev(self, tmp_path):
        git = build_git(tmp_path)
        classifier = FakeClassifier()
        service = build_service(git, tmp_path, classifier)
        service.CommitNormalizerService = normalized(DECISION)
        head = git.head_commit()

        result, error = await service.prepare("texto del chat", db=None)

        assert error is None
        assert result is not None
        assert result.status == "ready"
        assert result.document_type == "decision"
        assert result.category == "decisions"
        assert result.area == "sistemas"
        assert result.type_confidence == 0.9
        assert result.area_confidence == 0.9
        assert classifier.type_calls[0]["content"].startswith("---")
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_applies_the_classified_type_over_the_frontmatter(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path, FakeClassifier(type_choice="decision"))
        service.CommitNormalizerService = normalized(ARTIFACT)

        result, error = await service.prepare("texto del chat", db=None)

        assert error is None
        assert result is not None
        assert result.status == "ready"
        assert result.document_type == "decision"
        assert result.category == "decisions"
        assert "type: decision" in result.content
        assert "type: artifact" not in result.content

    @pytest.mark.asyncio
    async def test_prepare_asks_for_the_type_when_its_confidence_is_low(self, tmp_path):
        git = build_git(tmp_path)
        classifier = FakeClassifier(type_confidence=0.59)
        service = build_service(git, tmp_path, classifier)
        head = git.head_commit()

        result, error = await service.prepare(DECISION, db=None)

        assert error is None
        assert result is not None
        assert result.status == "needs_clarification"
        assert result.needs == "type"
        assert result.type_choices == tuple(
            candidate for candidate in PROMOTABLE_TYPES if candidate != "artifact"
        )
        assert classifier.area_calls == []
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_accepts_confidence_at_the_threshold(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(
            git,
            tmp_path,
            FakeClassifier(type_confidence=0.6, area_confidence=0.6),
        )

        result, error = await service.prepare(DECISION, db=None)

        assert error is None
        assert result is not None
        assert result.status == "ready"

    @pytest.mark.asyncio
    async def test_prepare_asks_for_the_area_when_its_confidence_is_low(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(
            git,
            tmp_path,
            FakeClassifier(area_confidence=0.2),
        )
        head = git.head_commit()

        result, error = await service.prepare(DECISION, db=None)

        assert error is None
        assert result is not None
        assert result.status == "needs_clarification"
        assert result.needs == "area"
        assert result.category == "decisions"
        assert [choice.area for choice in result.area_choices] == ["shared", "sistemas"]
        assert result.area_choices[1].description.startswith("Decisiones sobre el índice")
        assert result.area_choices[0].category == "decisions"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_uses_the_chosen_type_and_skips_type_classification(self, tmp_path):
        git = build_git(tmp_path)
        classifier = FakeClassifier(area_choice="shared")
        service = build_service(git, tmp_path, classifier)

        result, error = await service.prepare(
            DECISION, document_type="decision", db=None
        )

        assert error is None
        assert result is not None
        assert result.status == "ready"
        assert result.document_type == "decision"
        assert result.area == "shared"
        assert classifier.type_calls == []

    @pytest.mark.asyncio
    async def test_prepare_accepts_the_chosen_area_without_reclassifying(self, tmp_path):
        git = build_git(tmp_path)
        classifier = FakeClassifier()
        service = build_service(git, tmp_path, classifier)

        result, error = await service.prepare(DECISION, area="shared", db=None)

        assert error is None
        assert result is not None
        assert result.status == "ready"
        assert result.area == "shared"
        assert classifier.area_calls == []

    @pytest.mark.asyncio
    async def test_prepare_rejects_a_type_that_is_not_promotable(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        _result, error = await service.prepare(DECISION, document_type="job", db=None)

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_prepare_rejects_an_area_outside_the_category(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        _result, error = await service.prepare(DECISION, area="inexistente", db=None)

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_prepare_reports_an_unconfigured_category(self, tmp_path):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        service = build_service(git, tmp_path)

        _result, error = await service.prepare(DECISION, db=None)

        assert error is not None
        assert error.code == "AREA_NOT_CONFIGURED"

    @pytest.mark.asyncio
    async def test_prepare_rejects_a_type_outside_the_catalog_from_the_classifier(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path, FakeClassifier(type_choice="invented"))
        head = git.head_commit()

        _result, error = await service.prepare(DECISION, db=None)

        assert error is not None
        assert error.code == "INVALID_PROVIDER_OUTPUT"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_prepare_rejects_an_area_outside_the_catalog_from_the_classifier(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path, FakeClassifier(area_choice="inventada"))
        head = git.head_commit()

        _result, error = await service.prepare(DECISION, db=None)

        assert error is not None
        assert error.code == "INVALID_PROVIDER_OUTPUT"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_area_clarification_keeps_the_settled_type_confidence(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(
            git,
            tmp_path,
            FakeClassifier(type_confidence=0.8, area_confidence=0.2),
        )

        result, error = await service.prepare(DECISION, db=None)

        assert error is None
        assert result is not None
        assert result.status == "needs_clarification"
        assert result.needs == "area"
        assert result.type_confidence == 0.8

    @pytest.mark.asyncio
    async def test_prepare_applies_the_type_without_a_trailing_newline(self, tmp_path):
        git = build_git(tmp_path)
        content = "---\ntype: artifact\ntitle: Prueba\ndescription: Prueba.\n---"
        service = build_service(git, tmp_path)
        service.CommitNormalizerService = normalized(content)

        result, error = await service.prepare("texto del chat", db=None)

        assert error is None
        assert result is not None
        assert result.status == "ready"
        assert result.document_type == "decision"
        assert "type: decision" in result.content
        assert "type: artifact" not in result.content

    @pytest.mark.asyncio
    async def test_prepare_fails_when_jev_is_unavailable(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(
            git,
            tmp_path,
            FakeClassifier(error=ProviderUnavailableError("JEV is not configured.")),
        )
        head = git.head_commit()

        _result, error = await service.prepare(DECISION, db=None)

        assert error is not None
        assert error.code == "PROVIDER_UNAVAILABLE"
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
        assert result is not None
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
        assert result is not None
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
        assert isinstance(error, ValidationFailedError)
        assert error.details["attempts"] == 3
        assert error.details["validation_errors"][0]["code"] == "okf_frontmatter_missing"
        assert service.CommitNormalizerService.normalize.await_count == 3
        assert git.head_commit() == head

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
        assert isinstance(error, ValidationFailedError)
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
        assert result is not None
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
        assert isinstance(error, ValidationFailedError)
        assert error.details["attempts"] == 1
        assert service.CommitNormalizerService.normalize.await_count == 1


class TestCommit:
    @pytest.mark.asyncio
    async def test_commit_writes_into_the_prepared_destination(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        result, error = await service.commit(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
        )

        assert error is None
        assert result is not None
        assert result.path == "decisions/sistemas/almacen-vectorial-local.md"
        assert result.commit
        assert git.exists(result.path)
        assert result.reference.startswith(result.path)

    @pytest.mark.asyncio
    async def test_a_repeated_operation_returns_the_same_commit(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        first, error = await service.commit(
            DECISION, 7, "op-1", document_type="decision", area="sistemas"
        )
        head = git.head_commit()
        second, second_error = await service.commit(
            DECISION, 7, "op-1", document_type="decision", area="sistemas"
        )

        assert error is None
        assert second_error is None
        assert first is not None
        assert second is not None
        assert second.commit == first.commit
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_commit_requires_a_destination(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        head = git.head_commit()

        _result, error = await service.commit(DECISION, 7, "op-1")

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_an_unknown_type_is_rejected(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        content = DECISION.replace("type: decision", "type: invented")

        _result, error = await service.commit(
            content, 7, "op-1", document_type="decision", area="sistemas"
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_a_job_is_not_promotable(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        content = DECISION.replace("type: decision", "type: job")

        _result, error = await service.commit(
            content, 7, "op-1", document_type="job", area="sistemas"
        )

        assert error is not None
        assert error.code == "CATEGORY_NOT_PROMOTABLE"

    @pytest.mark.asyncio
    async def test_a_type_that_does_not_match_the_document_is_rejected(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        head = git.head_commit()

        _result, error = await service.commit(
            DECISION, 7, "op-1", document_type="artifact", area="sistemas"
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_an_area_outside_the_category_is_rejected(self, tmp_path):
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)
        head = git.head_commit()

        _result, error = await service.commit(
            DECISION, 7, "op-1", document_type="decision", area="inexistente"
        )

        assert error is not None
        assert error.code == "AREA_NOT_FOUND"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_an_area_whose_index_declares_another_type_is_rejected(self, tmp_path):
        git = build_git(tmp_path)
        path = "decisions/otra/index.md"
        git.write_atomic(path, area_index_content("artifacts", "Otra", "Otro alcance."))
        git.commit(
            [path],
            "Área inconsistente",
            CommitContext(user_id=1, user_label="Test", operation_id="seed-2"),
        )
        service = build_service(git, tmp_path)
        head = git.head_commit()

        _result, error = await service.commit(
            DECISION, 7, "op-1", document_type="decision", area="otra"
        )

        assert error is not None
        assert error.code == "AREA_NOT_FOUND"
        assert git.head_commit() == head

class TestDebugLogs:
    @pytest.mark.asyncio
    async def test_prepare_logs_each_destination_stage(
        self, tmp_path, debug_messages, monkeypatch
    ):
        from core.config.settings import settings

        monkeypatch.setattr(settings, "DEBUG_TRACE", True)
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        await service.prepare(DECISION, db=None)

        joined = "\n".join(debug_messages)
        assert "commit.prepare.request" in joined
        assert "commit.prepare.normalized" in joined
        assert "commit.prepare.type" in joined
        assert "commit.prepare.area" in joined
        assert "commit.prepare.ready" in joined

    @pytest.mark.asyncio
    async def test_prepare_logs_the_clarification_reason(
        self, tmp_path, debug_messages, monkeypatch
    ):
        from core.config.settings import settings

        monkeypatch.setattr(settings, "DEBUG_TRACE", True)
        git = build_git(tmp_path)
        service = build_service(
            git, tmp_path, FakeClassifier(area_confidence=0.2)
        )

        await service.prepare(DECISION, db=None)

        joined = "\n".join(debug_messages)
        assert '"clarification": true' in joined
        assert "commit.prepare.ready" not in joined

    @pytest.mark.asyncio
    async def test_prepare_is_silent_when_the_flag_is_off(
        self, tmp_path, debug_messages, monkeypatch
    ):
        from core.config.settings import settings

        monkeypatch.setattr(settings, "DEBUG_TRACE", False)
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        await service.prepare(DECISION, db=None)

        assert debug_messages == []

    @pytest.mark.asyncio
    async def test_commit_logs_the_validated_destination(
        self, tmp_path, debug_messages, monkeypatch
    ):
        from core.config.settings import settings

        monkeypatch.setattr(settings, "DEBUG_TRACE", True)
        git = build_git(tmp_path)
        service = build_service(git, tmp_path)

        await service.commit(
            DECISION, 7, "op-1", document_type="decision", area="sistemas"
        )

        joined = "\n".join(debug_messages)
        assert "commit.destination" in joined
        assert '"area": "sistemas"' in joined
        assert "commit.committed" in joined


MANIFEST = """---
type: artifact
title: Captura del índice
description: Imagen del panel de índices del corpus.
resource: artifacts/sistemas/captura.png
---

# Captura del índice
"""


class FakeOperationRepository:
    """Repositorio en memoria para observar la traza del flujo."""

    def __init__(self) -> None:
        self.rows: dict[str, CommitOperationState] = {}
        self._next_id = 1

    async def get_by_operation_id(self, user_id, operation_id, db=None):
        return self.rows.get(f"{user_id}:{operation_id}")

    async def create(self, user_id, operation_id, content, db=None):
        from dataclasses import replace

        from src.modules.knowledge.commit.schemas import CommitOperationState

        key = f"{user_id}:{operation_id}"
        if key in self.rows:
            return None
        row = CommitOperationState(
            id=self._next_id,
            user_id=user_id,
            operation_id=operation_id,
            status="needs_clarification",
            needs="",
            content=content,
            prepared_content="",
            document_type="",
            category="",
            area="",
            type_confidence=0.0,
            area_confidence=0.0,
            normalized=False,
            model="",
            path="",
            commit_sha="",
            failure_code="",
        )
        self._next_id += 1
        self.rows[key] = row
        return replace(row)

    async def update(self, row_id, data, db=None):
        from dataclasses import replace

        for key, row in self.rows.items():
            if row.id == row_id:
                updated = replace(row, **data)
                self.rows[key] = updated
                return updated
        return None


def build_flow_service(git, tmp_path, classifier=None):
    service = build_service(git, tmp_path, classifier)
    repository = FakeOperationRepository()
    service.KnowledgeCommitOperationRepository = cast(
        KnowledgeCommitOperationRepository, repository
    )
    return service, repository


class TestCommitOperationFlow:
    @pytest.mark.asyncio
    async def test_start_stores_the_prepared_document_without_writing(self, tmp_path):
        git = build_git(tmp_path)
        service, repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)
        head = git.head_commit()

        prepared, error = await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )

        assert error is None
        assert prepared is not None
        assert prepared.status == "ready"
        assert prepared.operation_id == "op-1"
        row = repository.rows["7:op-1"]
        assert row.prepared_content.startswith("---\ntype: decision")
        assert row.document_type == "decision"
        assert row.area == "sistemas"
        assert row.status == "ready"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_approve_writes_the_stored_snapshot(self, tmp_path):
        git = build_git(tmp_path)
        service, repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)
        await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )

        result, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is None
        assert result is not None
        assert result.status == "committed"
        assert result.commit
        assert result.path.startswith("decisions/sistemas/")
        assert repository.rows["7:op-1"].status == "committed"
        assert repository.rows["7:op-1"].commit_sha == result.commit
        assert git.head_commit() == result.commit

    @pytest.mark.asyncio
    async def test_approving_twice_replays_the_same_commit(self, tmp_path):
        git = build_git(tmp_path)
        service, _repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)
        await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )
        first, _error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )
        head = git.head_commit()

        second, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is None
        assert first is not None
        assert second is not None
        assert second.commit == first.commit
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_reject_keeps_the_prepared_document_and_writes_nothing(
        self, tmp_path
    ):
        git = build_git(tmp_path)
        service, repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)
        await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )
        head = git.head_commit()

        rejected, error = await service.reject(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is None
        assert rejected is not None
        assert rejected.status == "rejected"
        row = repository.rows["7:op-1"]
        assert row.status == "rejected"
        assert row.prepared_content.startswith("---\ntype: decision")
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_reusing_an_operation_with_another_document_is_a_conflict(
        self, tmp_path
    ):
        git = build_git(tmp_path)
        service, _repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)
        await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )

        _prepared, error = await service.start(
            DECISION.replace("SQLite", "otro almacén"),
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )

        assert error is not None
        assert error.code == "COMMIT_CONFLICT"

    @pytest.mark.asyncio
    async def test_approve_requires_a_prepared_operation(self, tmp_path):
        git = build_git(tmp_path)
        service, _repository = build_flow_service(
            git, tmp_path, FakeClassifier(type_confidence=0.3)
        )
        service.CommitNormalizerService = normalized(DECISION)
        await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        _result, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is not None
        assert error.code == "COMMIT_NOT_PREPARED"

    @pytest.mark.asyncio
    async def test_operations_are_isolated_per_user(self, tmp_path):
        git = build_git(tmp_path)
        service, _repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)
        await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="decision",
            area="sistemas",
            db=None,
        )

        _result, error = await service.approve(
            user_id=8, operation_id="op-1", db=None
        )

        assert error is not None
        assert error.code == "COMMIT_OPERATION_NOT_FOUND"

    @pytest.mark.asyncio
    async def test_text_documents_cannot_choose_the_artifact_type(self, tmp_path):
        git = build_git(tmp_path)
        service, _repository = build_flow_service(git, tmp_path)
        service.CommitNormalizerService = normalized(DECISION)

        _prepared, error = await service.start(
            DECISION,
            user_id=7,
            operation_id="op-1",
            document_type="artifact",
            db=None,
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_artifact_is_offered_only_for_non_text_manifests(self, tmp_path):
        git = build_git(tmp_path)
        manifest_service, _repository = build_flow_service(
            git, tmp_path, FakeClassifier(type_confidence=0.3)
        )
        manifest_service.CommitNormalizerService = normalized(MANIFEST)
        text_service, _repository = build_flow_service(
            git, tmp_path, FakeClassifier(type_confidence=0.3)
        )
        text_service.CommitNormalizerService = normalized(DECISION)

        manifest, error = await manifest_service.prepare(MANIFEST, db=None)
        text, _error = await text_service.prepare(DECISION, db=None)

        assert error is None
        assert manifest is not None
        assert text is not None
        assert "artifact" in manifest.type_choices
        assert "artifact" not in text.type_choices


@pytest.mark.asyncio
async def test_trace_records_validation_classification_and_prepared_snapshot(
    tmp_path, trace_run
):
    git = build_git(tmp_path)
    service = build_service(git, tmp_path, FakeClassifier())
    service.CommitNormalizerService = normalized(DECISION)
    head = git.head_commit()

    result, error = await service.prepare("texto del chat", db=None)

    assert error is None
    assert git.head_commit() == head
    assert [event["event"] for event in trace_run] == [
        "commit.validation.result",
        "commit.classifier.type",
        "commit.classifier.area",
        "commit.prepared",
    ]
    validation = trace_run[0]["data"]
    assert validation["attempt"] == 1
    assert validation["issue_codes"] == []
    chosen_type = trace_run[1]["data"]
    assert chosen_type["source"] == "classifier"
    assert chosen_type["choice"] == "decision"
    assert chosen_type["confidence"] == 0.9
    assert chosen_type["clarification"] is False
    chosen_area = trace_run[2]["data"]
    assert chosen_area["choice"] == "sistemas"
    assert chosen_area["confidence"] == 0.9
    prepared = trace_run[3]["data"]
    assert prepared["document_type"] == "decision"
    assert prepared["category"] == "decisions"
    assert prepared["area"] == "sistemas"
    assert prepared["normalized"] is True
    assert prepared["type_confidence"] == 0.9


@pytest.mark.asyncio
async def test_trace_records_a_type_clarification_without_classifying_area(
    tmp_path, trace_run
):
    git = build_git(tmp_path)
    head = git.head_commit()
    service = build_service(
        git, tmp_path, FakeClassifier(type_confidence=0.2)
    )
    service.CommitNormalizerService = normalized(DECISION)

    result, error = await service.prepare("texto del chat", db=None)

    assert error is None
    assert result is not None
    assert result.status == "needs_clarification"
    assert git.head_commit() == head
    assert [event["event"] for event in trace_run] == [
        "commit.validation.result",
        "commit.classifier.type",
        "commit.clarification",
    ]
    assert trace_run[1]["data"]["clarification"] is True
    clarification = trace_run[2]["data"]
    assert clarification["needs"] == "type"
    assert clarification["type_confidence"] == 0.2
    assert clarification["document_type"] == ""


@pytest.mark.asyncio
async def test_trace_records_a_normalizer_failure_stage(tmp_path, trace_run):
    from unittest.mock import AsyncMock

    git = build_git(tmp_path)
    service = build_service(git, tmp_path, FakeClassifier())
    failing = AsyncMock()
    failing.normalize.return_value = (
        None,
        ProviderUnavailableError("The commit normalizer is not configured."),
    )
    service.CommitNormalizerService = failing

    result, error = await service.prepare("texto del chat", db=None)

    assert result is None
    assert error is not None
    assert [event["event"] for event in trace_run] == ["commit.prepare.failed"]
    assert trace_run[0]["data"]["stage"] == "normalize"
    assert trace_run[0]["data"]["code"] == "PROVIDER_UNAVAILABLE"


@pytest.mark.asyncio
async def test_no_trace_events_without_a_bound_context(tmp_path, trace_events):
    git = build_git(tmp_path)
    service = build_service(git, tmp_path, FakeClassifier())
    service.CommitNormalizerService = normalized(DECISION)

    await service.prepare("texto del chat", db=None)

    assert trace_events == []
