"""Snapshot persistido de una promoción multi-documento.

La operación conserva el contenido original, todos los documentos preparados
con su destino y sus enlaces Markdown, los estados de especialista y
rectificación, la aclaración pendiente y la decisión final. La aprobación
posterior escribe exactamente ese snapshot: nunca un payload reenviado por el
cliente. Declinar borra los cuerpos pendientes y deja solo la traza mínima.
"""

import asyncio
import json
import re
from dataclasses import replace
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.database.exceptions import DatabaseIntegrityError
from src.modules.ai.errors import ProviderUnavailableError
from src.modules.ai.normalizer.services import CommitPerspectiveDraft
from src.modules.documents.areas import area_index_content
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.knowledge.commit.constants import (
    COMMIT_ACTION_APPROVE,
    COMMIT_ACTION_DECLINE,
    COMMIT_COMMITTED,
    COMMIT_FAILED,
    COMMIT_NEEDS_CLARIFICATION,
    COMMIT_READY,
    COMMIT_REJECTED,
    RECTIFICATION_APPLIED,
    RECTIFICATION_FAILED,
    RECTIFICATION_NONE,
    SPECIALIST_DONE,
)
from src.modules.knowledge.commit.models import KnowledgeCommitOperation
from src.modules.knowledge.commit.repository import (
    KnowledgeCommitOperationRepository,
)
from src.modules.knowledge.commit.schemas import (
    AreaChoice,
    CommitClarification,
    CommitDecision,
    CommitOperationSnapshot,
    CommitOperationState,
    DocumentClarificationChoice,
    PreparedCommitDocument,
    PreparedDocumentLink,
)
from src.modules.knowledge.commit.services import KnowledgeCommitService
from src.modules.knowledge.commit.specialists import (
    DEFAULT_SPECIALIST,
    CommitNormalizerSpecialist,
    CommitSpecialistCoordinator,
    SpecialistDraft,
    SpecialistInput,
)
from src.modules.knowledge.promotion.services import PromotionService


ORIGINAL = "# Conversación\n\nContenido original del chat que originó la promoción.\n"

DEFINITION_DOC = """---
type: definition
title: Índice vectorial local
description: Definición del índice vectorial del corpus.
---

# Índice vectorial local

Se guarda en SQLite y se reconstruye desde Git.
"""

DECISION_DOC = """---
type: decision
title: Adoptar SQLite para vectores
description: Decisión sobre el almacén vectorial.
---

# Adoptar SQLite para vectores

Ver [Índice vectorial local](../definitions/sistemas/indice-vectorial-local.md).
"""


def build_snapshot() -> CommitOperationSnapshot:
    links = (
        PreparedDocumentLink(
            path="definitions/sistemas/indice-vectorial-local.md",
            title="Índice vectorial local",
            description="Definición del índice vectorial del corpus.",
        ),
    )
    documents = (
        PreparedCommitDocument(
            document_id="doc-definition",
            title="Índice vectorial local",
            content=DEFINITION_DOC,
            document_type="definition",
            category="definitions",
            area="sistemas",
            path="definitions/sistemas/indice-vectorial-local.md",
            status=COMMIT_READY,
            specialist="architecture",
            specialist_status=SPECIALIST_DONE,
            rectification_status=RECTIFICATION_NONE,
        ),
        PreparedCommitDocument(
            document_id="doc-decision",
            title="Adoptar SQLite para vectores",
            content=DECISION_DOC,
            document_type="decision",
            category="decisions",
            area="sistemas",
            path="decisions/sistemas/adoptar-sqlite-para-vectores.md",
            status=COMMIT_READY,
            links=links,
            specialist="architecture",
            specialist_status=SPECIALIST_DONE,
            rectification_status=RECTIFICATION_APPLIED,
            rectification_attempts=1,
        ),
    )
    clarification = CommitClarification(
        needs="area",
        message="The Knowledge area needs clarification.",
        document_ids=("doc-decision",),
        type_choices=("definition", "decision"),
        area_choices=(
            AreaChoice(
                category="decisions",
                area="sistemas",
                description="Decisiones sobre el índice vectorial y SQLite.",
            ),
        ),
    )
    return CommitOperationSnapshot(documents=documents, clarification=clarification)


@pytest.fixture
async def commit_sessions(tmp_path):
    """Sesiones sobre un SQLite real: el snapshot debe sobrevivir a la recarga."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'commit.db').as_posix()}"
    )
    async with engine.begin() as connection:
        await connection.run_sync(KnowledgeCommitOperation.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def build_operation_service() -> KnowledgeCommitService:
    service = KnowledgeCommitService()
    service.KnowledgeCommitOperationRepository = KnowledgeCommitOperationRepository()
    return service


class TestSnapshotPersistence:
    @pytest.mark.asyncio
    async def test_create_and_load_the_full_snapshot(self, commit_sessions):
        snapshot = build_snapshot()
        repository = KnowledgeCommitOperationRepository()

        async with commit_sessions() as db:
            created = await repository.create(
                7,
                "op-1",
                ORIGINAL,
                documents=snapshot.documents,
                clarification=snapshot.clarification,
                db=db,
            )

        async with commit_sessions() as db:
            loaded = await repository.get_by_operation_id(7, "op-1", db=db)

        assert created is not None
        assert loaded is not None
        assert loaded.operation_id == "op-1"
        assert loaded.status == COMMIT_NEEDS_CLARIFICATION
        assert loaded.content == ORIGINAL
        assert loaded.documents == snapshot.documents
        assert loaded.documents[0].content == DEFINITION_DOC
        assert loaded.documents[1].links == snapshot.documents[1].links
        assert loaded.documents[1].links[0].path.endswith(
            "indice-vectorial-local.md"
        )
        assert loaded.documents[1].specialist == "architecture"
        assert loaded.documents[1].specialist_status == SPECIALIST_DONE
        assert loaded.documents[1].rectification_status == RECTIFICATION_APPLIED
        assert loaded.documents[1].rectification_attempts == 1
        assert loaded.clarification == snapshot.clarification
        assert loaded.decision is None

    @pytest.mark.asyncio
    async def test_resuming_with_the_same_operation_id_returns_the_snapshot(
        self, commit_sessions
    ):
        snapshot = build_snapshot()
        repository = KnowledgeCommitOperationRepository()

        async with commit_sessions() as db:
            created = await repository.create(
                7,
                "op-1",
                ORIGINAL,
                documents=snapshot.documents,
                clarification=snapshot.clarification,
                db=db,
            )
            decision = CommitDecision(
                action="approve",
                status=COMMIT_COMMITTED,
                at="2026-11-07T12:00:00+00:00",
                user_id=7,
                commit="a" * 40,
            )
            await repository.update(
                created.id,
                {"clarification": None, "decision": decision},
                db=db,
            )

        async with commit_sessions() as db:
            resumed = await repository.get_by_operation_id(7, "op-1", db=db)

        assert resumed is not None
        assert resumed.operation_id == "op-1"
        assert resumed.documents == snapshot.documents
        assert resumed.clarification is None
        assert resumed.decision == decision

    @pytest.mark.asyncio
    async def test_operations_are_isolated_by_user(self, commit_sessions):
        snapshot = build_snapshot()
        repository = KnowledgeCommitOperationRepository()

        async with commit_sessions() as db:
            owned = await repository.create(
                7, "op-1", ORIGINAL, documents=snapshot.documents, db=db
            )
            other = await repository.create(8, "op-1", ORIGINAL, db=db)

            missing = await repository.get_by_operation_id(8, "op-2", db=db)
            foreign_update = await repository.update(
                owned.id, {"status": COMMIT_COMMITTED}, db=db, user_id=8
            )
            own_update = await repository.update(
                owned.id, {"status": COMMIT_COMMITTED}, db=db, user_id=7
            )
            other_loaded = await repository.get_by_operation_id(8, "op-1", db=db)

        assert other is not None
        assert owned.id != other.id
        assert missing is None
        assert foreign_update is None
        assert own_update is not None
        assert own_update.status == COMMIT_COMMITTED
        assert other_loaded is not None
        assert other_loaded.documents == ()
        assert other_loaded.status == COMMIT_NEEDS_CLARIFICATION

    @pytest.mark.asyncio
    async def test_the_operation_id_is_unique_per_user(self, commit_sessions):
        repository = KnowledgeCommitOperationRepository()

        async with commit_sessions() as db:
            await repository.create(7, "op-1", ORIGINAL, db=db)
            with pytest.raises(DatabaseIntegrityError):
                await repository.create(7, "op-1", ORIGINAL, db=db)

        async with commit_sessions() as db:
            assert await repository.create(7, "op-2", ORIGINAL, db=db) is not None
            assert await repository.create(8, "op-1", ORIGINAL, db=db) is not None


class TestDecline:
    @pytest.mark.asyncio
    async def test_decline_clears_pending_content_and_keeps_the_trace(
        self, commit_sessions
    ):
        snapshot = build_snapshot()
        repository = KnowledgeCommitOperationRepository()
        service = build_operation_service()

        async with commit_sessions() as db:
            row = await repository.create(
                7,
                "op-1",
                ORIGINAL,
                documents=snapshot.documents,
                clarification=snapshot.clarification,
                db=db,
            )
            await repository.update(
                row.id,
                {
                    "status": COMMIT_READY,
                    "prepared_content": DECISION_DOC,
                    "document_type": "decision",
                    "category": "decisions",
                    "area": "sistemas",
                    "type_confidence": 0.9,
                    "area_confidence": 0.8,
                    "normalized": True,
                    "model": "vendor/normalizer",
                    "path": "decisions/sistemas/adoptar-sqlite-para-vectores.md",
                },
                db=db,
            )

            declined, error = await service.decline(
                user_id=7, operation_id="op-1", db=db
            )

        assert error is None
        assert declined.status == COMMIT_REJECTED
        assert declined.operation_id == "op-1"
        assert declined.user_id == 7
        assert declined.content == ""
        assert declined.prepared_content == ""
        assert declined.documents == ()
        assert declined.clarification is None
        assert declined.document_type == ""
        assert declined.category == ""
        assert declined.area == ""
        assert declined.type_confidence == 0.0
        assert declined.area_confidence == 0.0
        assert declined.normalized is False
        assert declined.model == ""
        assert declined.path == ""
        assert declined.commit_sha == ""
        assert declined.decision is not None
        assert declined.decision.action == COMMIT_ACTION_DECLINE
        assert declined.decision.status == COMMIT_REJECTED
        assert declined.decision.user_id == 7
        assert declined.decision.at

        async with commit_sessions() as db:
            reloaded = await repository.get_by_operation_id(7, "op-1", db=db)

        assert reloaded is not None
        assert reloaded.status == COMMIT_REJECTED
        assert reloaded.documents == ()
        assert reloaded.clarification is None
        assert reloaded.prepared_content == ""
        assert reloaded.decision == declined.decision

    @pytest.mark.asyncio
    async def test_declining_twice_is_idempotent(self, commit_sessions):
        repository = KnowledgeCommitOperationRepository()
        service = build_operation_service()

        async with commit_sessions() as db:
            await repository.create(7, "op-1", ORIGINAL, db=db)
            first, error = await service.decline(
                user_id=7, operation_id="op-1", db=db
            )
            second, second_error = await service.decline(
                user_id=7, operation_id="op-1", db=db
            )

        assert error is None
        assert second_error is None
        assert second.decision == first.decision
        assert second.status == COMMIT_REJECTED

    @pytest.mark.asyncio
    async def test_a_committed_operation_cannot_be_declined(self, commit_sessions):
        snapshot = build_snapshot()
        repository = KnowledgeCommitOperationRepository()
        service = build_operation_service()

        async with commit_sessions() as db:
            row = await repository.create(
                7, "op-1", ORIGINAL, documents=snapshot.documents, db=db
            )
            await repository.update(
                row.id,
                {"status": COMMIT_COMMITTED, "commit_sha": "b" * 40},
                db=db,
            )

            _declined, error = await service.decline(
                user_id=7, operation_id="op-1", db=db
            )
            stored = await repository.get_by_operation_id(7, "op-1", db=db)

        assert error is not None
        assert error.code == "COMMIT_ALREADY_COMMITTED"
        assert stored is not None
        assert stored.status == COMMIT_COMMITTED
        assert stored.documents == snapshot.documents
        assert stored.commit_sha == "b" * 40

    @pytest.mark.asyncio
    async def test_decline_requires_the_owning_user(self, commit_sessions):
        repository = KnowledgeCommitOperationRepository()
        service = build_operation_service()

        async with commit_sessions() as db:
            await repository.create(7, "op-1", ORIGINAL, db=db)
            _declined, error = await service.decline(
                user_id=8, operation_id="op-1", db=db
            )
            stored = await repository.get_by_operation_id(7, "op-1", db=db)

        assert error is not None
        assert error.code == "COMMIT_OPERATION_NOT_FOUND"
        assert stored is not None
        assert stored.status == COMMIT_NEEDS_CLARIFICATION


# --- Especialistas, rectificación y documentos relacionados -----------------

DEFINITION_DRAFT = """---
type: definition
title: Índice vectorial local
description: Definición del índice vectorial del corpus.
---

# Índice vectorial local

Se guarda en SQLite y se reconstruye desde Git.
"""

DECISION_DRAFT = """---
type: decision
title: Adoptar SQLite para vectores
description: Decisión sobre el almacén vectorial.
---

# Adoptar SQLite para vectores

El índice se reconstruye desde Git.
"""

INVALID_DRAFT = """---
type: decision
title: Sin descripción
---

# Sin descripción

El destino todavía no está completo.
"""

CANONICAL_PATH = re.compile(
    r"^(definitions|workflows|reports|decisions|artifacts)/"
    r"[a-z0-9]+(?:-[a-z0-9]+)*/[a-z0-9]+(?:-[a-z0-9]+)*\.md$"
)


def draft_for(input: SpecialistInput) -> SpecialistDraft:
    """Documento válido y distinto por perspectiva."""
    title = f"Perspectiva {input.perspective}"
    return SpecialistDraft(
        content=(
            "---\n"
            "type: decision\n"
            f"title: {title}\n"
            f"description: Vista de {input.perspective}.\n"
            "---\n\n"
            f"# {title}\n\n"
            f"Cuerpo de la perspectiva {input.perspective}.\n"
        ),
        document_type="decision",
        category="decisions",
        area="sistemas",
        title=title,
    )


class ScriptedSpecialist:
    """Especialista de prueba que produce un documento válido por perspectiva."""

    name = DEFAULT_SPECIALIST

    def __init__(self) -> None:
        self.calls: list[SpecialistInput] = []

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        self.calls.append(input)
        return draft_for(input)


class BarrierSpecialist(ScriptedSpecialist):
    """Demuestra concurrencia: cada borrador espera al resto del conjunto."""

    def __init__(self, participants: int) -> None:
        super().__init__()
        self._barrier = asyncio.Barrier(participants)

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        await asyncio.wait_for(self._barrier.wait(), timeout=2)
        return await super().draft(input)


class RectificationSpecialist:
    """Devuelve un borrador inicial y, en la rectificación, otro fijo."""

    name = DEFAULT_SPECIALIST

    def __init__(self, first: SpecialistDraft, second: SpecialistDraft) -> None:
        self._first = first
        self._second = second
        self.calls: list[SpecialistInput] = []

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        self.calls.append(input)
        return self._second if input.previous else self._first


class FlakySpecialist(ScriptedSpecialist):
    """Falla una perspectiva concreta para probar el conjunto sin confirmar."""

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        self.calls.append(input)
        if input.perspective == "fail":
            raise ProviderUnavailableError("The specialist is unavailable.")
        return draft_for(input)


class ContextAwareSpecialist(ScriptedSpecialist):
    """Registra cuándo se resuelve su contexto y qué recibe cada borrador."""

    def __init__(self) -> None:
        super().__init__()
        self.sentinel = object()
        self.contexts = 0
        self.order: list[str] = []
        self.settings_seen: list[object] = []

    async def context(self, *, db=None, cache=None):
        self.contexts += 1
        self.order.append("context")
        return self.sentinel

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        self.order.append("draft")
        self.settings_seen.append(input.settings)
        return await super().draft(input)


class TwoPerspectiveSpecialist:
    """Un documento de definición y otro de decisión, sin enlaces previos."""

    name = DEFAULT_SPECIALIST

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        if input.perspective == "definition":
            return SpecialistDraft(
                content=DEFINITION_DRAFT,
                document_type="definition",
                category="definitions",
                area="shared",
                title="Índice vectorial local",
            )
        return SpecialistDraft(
            content=DECISION_DRAFT,
            document_type="decision",
            category="decisions",
            area="sistemas",
            title="Adoptar SQLite para vectores",
        )


class OneInvalidAreaSpecialist:
    """Un documento válido y otro con un área que no existe en el corpus."""

    name = DEFAULT_SPECIALIST

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        if input.perspective == "definition":
            return SpecialistDraft(
                content=DEFINITION_DRAFT,
                document_type="definition",
                category="definitions",
                area="shared",
                title="Índice vectorial local",
            )
        return SpecialistDraft(
            content=DECISION_DRAFT,
            document_type="decision",
            category="decisions",
            area="inexistente",
            title="Adoptar SQLite para vectores",
        )


class WrongTypeSpecialist:
    """Propone un destino de artefacto para contenido textual."""

    name = DEFAULT_SPECIALIST

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        return SpecialistDraft(
            content=DECISION_DRAFT,
            document_type="artifact",
            category="artifacts",
            area="shared",
            title="Adoptar SQLite para vectores",
        )


class RecordingOperationRepository:
    """Repositorio en memoria que conserva el snapshot y cada actualización."""

    def __init__(self) -> None:
        self.rows: dict[str, CommitOperationState] = {}
        self.updates: list[dict] = []
        self._next_id = 1

    async def get_by_operation_id(self, user_id, operation_id, db=None):
        return self.rows.get(f"{user_id}:{operation_id}")

    async def create(
        self,
        user_id,
        operation_id,
        content,
        documents=(),
        clarification=None,
        decision=None,
        db=None,
    ):
        key = f"{user_id}:{operation_id}"
        if key in self.rows:
            return None
        row = CommitOperationState(
            id=self._next_id,
            user_id=user_id,
            operation_id=operation_id,
            status=COMMIT_NEEDS_CLARIFICATION,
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
            documents=tuple(documents),
            clarification=clarification,
            decision=decision,
        )
        self._next_id += 1
        self.rows[key] = row
        return row

    async def update(self, row_id, data, db=None, *, user_id=None):
        self.updates.append(dict(data))
        for key, row in self.rows.items():
            if row.id != row_id:
                continue
            if user_id is not None and row.user_id != user_id:
                return None
            updated = replace(row, **data)
            self.rows[key] = updated
            return updated
        return None


def build_promotion_git(tmp_path) -> GitService:
    """Corpus con las áreas autorizadas que los especialistas pueden elegir."""
    git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
    git.ensure_repository()
    context = CommitContext(user_id=1, user_label="Test", operation_id="seed")
    for category, area, title, description in (
        (
            "decisions",
            "sistemas",
            "Decisiones de sistemas",
            "Decisiones sobre arquitectura y almacenamiento.",
        ),
        (
            "definitions",
            "shared",
            "Definiciones compartidas",
            "Definiciones transversales del corpus.",
        ),
        (
            "definitions",
            "sistemas",
            "Definiciones de sistemas",
            "Definiciones de arquitectura y almacenamiento.",
        ),
        (
            "reports",
            "shared",
            "Informes compartidos",
            "Informes transversales del corpus.",
        ),
        (
            "workflows",
            "shared",
            "Flujos compartidos",
            "Flujos transversales del corpus.",
        ),
    ):
        path = f"{category}/{area}/index.md"
        git.write_atomic(path, area_index_content(category, title, description))
        git.commit([path], f"Área {category}/{area}", context)
    return git


def build_multi_document_service(git, tmp_path, specialist):
    coordinator = CommitSpecialistCoordinator(
        specialists={DEFAULT_SPECIALIST: specialist}
    )
    service = KnowledgeCommitService(
        git=git,
        locator=RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge"),
        coordinator=coordinator,
    )
    repository = RecordingOperationRepository()
    service.KnowledgeCommitOperationRepository = repository
    return service, repository


class TestSpecialistPromotion:
    @pytest.mark.asyncio
    async def test_specialists_run_concurrently_and_results_are_persisted(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        specialist = BarrierSpecialist(3)
        service, repository = build_multi_document_service(git, tmp_path, specialist)
        head = git.head_commit()

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture", "security", "operations"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert result.status == COMMIT_READY
        assert len(result.documents) == 3
        assert len(specialist.calls) == 3
        assert len(repository.rows["7:op-1"].documents) == 3
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_rectification_runs_at_most_once(self, tmp_path):
        git = build_promotion_git(tmp_path)
        specialist = RectificationSpecialist(
            SpecialistDraft(
                content=INVALID_DRAFT,
                document_type="decision",
                category="decisions",
                area="sistemas",
                title="Sin descripción",
            ),
            SpecialistDraft(
                content=INVALID_DRAFT,
                document_type="decision",
                category="decisions",
                area="sistemas",
                title="Sin descripción",
            ),
        )
        service, _repository = build_multi_document_service(git, tmp_path, specialist)

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture",),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert result is not None
        assert result.status == COMMIT_NEEDS_CLARIFICATION
        assert result.clarification is not None
        assert result.clarification.document_ids == (result.documents[0].document_id,)
        assert result.documents[0].rectification_attempts == 1
        assert result.documents[0].rectification_status == RECTIFICATION_FAILED
        assert len(specialist.calls) == 2
        assert specialist.calls[1].previous == INVALID_DRAFT
        assert specialist.calls[1].issues

    @pytest.mark.asyncio
    async def test_rectification_resolves_the_issue_in_the_single_round(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        specialist = RectificationSpecialist(
            SpecialistDraft(
                content=INVALID_DRAFT,
                document_type="decision",
                category="decisions",
                area="sistemas",
                title="Sin descripción",
            ),
            SpecialistDraft(
                content=DECISION_DRAFT,
                document_type="decision",
                category="decisions",
                area="sistemas",
                title="Adoptar SQLite para vectores",
            ),
        )
        service, _repository = build_multi_document_service(git, tmp_path, specialist)

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture",),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert result.status == COMMIT_READY
        assert result.documents[0].rectification_attempts == 1
        assert result.documents[0].rectification_status == RECTIFICATION_APPLIED
        assert len(specialist.calls) == 2

    @pytest.mark.asyncio
    async def test_prepared_documents_include_descriptive_markdown_links(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        service, _repository = build_multi_document_service(
            git, tmp_path, TwoPerspectiveSpecialist()
        )

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("definition", "decision"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        documents = {document.document_type: document for document in result.documents}
        definition = documents["definition"]
        decision = documents["decision"]
        assert definition.path == "definitions/shared/indice-vectorial-local.md"
        assert decision.path == "decisions/sistemas/adoptar-sqlite-para-vectores.md"

        link = decision.links[0]
        assert link.path == definition.path
        assert link.title == "Índice vectorial local"
        assert link.description == "Definición del índice vectorial del corpus."
        assert f"[{link.title}]({link.path})" in decision.content
        assert link.description in decision.content
        assert f"[{decision.title}]({decision.path})" in definition.content

    @pytest.mark.asyncio
    async def test_link_targets_are_canonical_destination_paths(self, tmp_path):
        git = build_promotion_git(tmp_path)
        service, _repository = build_multi_document_service(
            git, tmp_path, TwoPerspectiveSpecialist()
        )

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("definition", "decision"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        for document in result.documents:
            assert CANONICAL_PATH.fullmatch(document.path), document.path
            for link in document.links:
                assert CANONICAL_PATH.fullmatch(link.path), link.path

    @pytest.mark.asyncio
    async def test_no_fixed_document_count_cap(self, tmp_path):
        git = build_promotion_git(tmp_path)
        specialist = ScriptedSpecialist()
        service, repository = build_multi_document_service(git, tmp_path, specialist)
        perspectives = tuple(f"perspective-{index}" for index in range(9))

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=perspectives,
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert len(result.documents) == len(perspectives)
        assert len(specialist.calls) == len(perspectives)
        assert len(repository.rows["7:op-1"].documents) == len(perspectives)

    @pytest.mark.asyncio
    async def test_blank_perspectives_are_rejected(self, tmp_path):
        git = build_promotion_git(tmp_path)
        specialist = ScriptedSpecialist()
        service, repository = build_multi_document_service(
            git, tmp_path, specialist
        )

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("", "   "),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert result is None
        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert specialist.calls == []
        assert repository.rows == {}

    @pytest.mark.asyncio
    async def test_duplicate_perspectives_are_rejected_ignoring_case_and_diacritics(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        specialist = ScriptedSpecialist()
        service, repository = build_multi_document_service(
            git, tmp_path, specialist
        )

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("Arquitectura", "arquitectura", "Diseño", "diseno"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert result is None
        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert specialist.calls == []
        assert repository.rows == {}

    @pytest.mark.asyncio
    async def test_distinct_perspectives_run_once_each(self, tmp_path):
        git = build_promotion_git(tmp_path)
        specialist = ScriptedSpecialist()
        service, _repository = build_multi_document_service(
            git, tmp_path, specialist
        )
        perspectives = (
            "Architecture",
            "Security",
            "Arquitectura de datos",
            "Operaciones",
        )

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=perspectives,
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert len(result.documents) == len(perspectives)
        assert sorted(call.perspective for call in specialist.calls) == sorted(
            perspectives
        )

    @pytest.mark.asyncio
    async def test_a_specialist_failure_leaves_the_operation_unconfirmed(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        specialist = FlakySpecialist()
        service, repository = build_multi_document_service(git, tmp_path, specialist)
        head = git.head_commit()

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture", "fail"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert result is None
        assert error is not None
        assert error.code == "PROVIDER_UNAVAILABLE"
        stored = repository.rows["7:op-1"]
        assert stored.status == COMMIT_FAILED
        assert stored.documents == ()
        assert stored.clarification is None
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_links_do_not_create_a_knowledge_relations_mirror(self, tmp_path):
        git = build_promotion_git(tmp_path)
        service, repository = build_multi_document_service(
            git, tmp_path, TwoPerspectiveSpecialist()
        )

        with patch.object(
            PromotionService,
            "__init__",
            side_effect=AssertionError("the relation repository was used"),
        ):
            result, error = await service.prepare_documents(
                ORIGINAL,
                perspectives=("definition", "decision"),
                user_id=7,
                operation_id="op-1",
                db=None,
            )

        assert error is None
        assert all(document.links for document in result.documents)
        persisted = json.dumps(repository.updates[-1], default=str)
        assert "knowledge_relations" not in persisted
        assert '"relation' not in persisted.lower()

    @pytest.mark.asyncio
    async def test_the_default_specialist_reuses_the_configured_normalizer(self):
        class FakeNormalizer:
            def __init__(self) -> None:
                self.calls: list[dict] = []

            async def draft_perspective(self, content, **kwargs):
                self.calls.append({"content": content, **kwargs})
                return (
                    CommitPerspectiveDraft(
                        content=DEFINITION_DRAFT,
                        document_type="definition",
                        category="definitions",
                        area="shared",
                        title="Índice vectorial local",
                        model="vendor/normalizer",
                    ),
                    None,
                )

        normalizer = FakeNormalizer()
        specialist = CommitNormalizerSpecialist(normalizer)
        input = SpecialistInput(
            content=ORIGINAL,
            perspective="architecture",
            destinations=(
                AreaChoice(
                    category="definitions",
                    area="shared",
                    description="Definiciones transversales.",
                ),
            ),
            types=("definition", "decision"),
            locale="es",
        )

        draft = await specialist.draft(input)

        assert draft.content == DEFINITION_DRAFT
        assert draft.document_type == "definition"
        assert draft.category == "definitions"
        assert draft.area == "shared"
        assert draft.model == "vendor/normalizer"
        assert normalizer.calls[0]["perspective"] == "architecture"
        assert normalizer.calls[0]["destinations"] == input.destinations
        assert normalizer.calls[0]["locale"] == "es"

    @pytest.mark.asyncio
    async def test_approval_requires_a_ready_multi_document_operation(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        service, _repository = build_multi_document_service(
            git, tmp_path, OneInvalidAreaSpecialist()
        )
        prepared, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("definition", "decision"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )
        assert error is None
        assert prepared.status == COMMIT_NEEDS_CLARIFICATION
        head = git.head_commit()

        approved, approve_error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert approved is None
        assert approve_error is not None
        assert approve_error.code == "COMMIT_NOT_PREPARED"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_the_fan_out_resolves_the_specialist_context_once(self, tmp_path):
        git = build_promotion_git(tmp_path)
        specialist = ContextAwareSpecialist()
        service, _repository = build_multi_document_service(git, tmp_path, specialist)

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture", "security", "operations"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert result is not None
        assert specialist.contexts == 1
        assert specialist.order[0] == "context"
        assert specialist.order.count("context") == 1
        assert all(settings is specialist.sentinel for settings in specialist.settings_seen)

    @pytest.mark.asyncio
    async def test_the_default_specialist_resolves_the_provider_once(self, tmp_path):
        class FakeNormalizer:
            def __init__(self) -> None:
                self.provider_calls = 0
                self.draft_calls = 0
                self.provider = object()

            async def perspective_provider(self, *, db=None, cache=None):
                self.provider_calls += 1
                return self.provider, None

            async def draft_perspective(self, content, **kwargs):
                self.draft_calls += 1
                assert kwargs["provider"] is self.provider
                return (
                    CommitPerspectiveDraft(
                        content=DEFINITION_DRAFT,
                        document_type="definition",
                        category="definitions",
                        area="shared",
                        title="Índice vectorial local",
                        model="vendor/normalizer",
                    ),
                    None,
                )

        git = build_promotion_git(tmp_path)
        normalizer = FakeNormalizer()
        service, _repository = build_multi_document_service(
            git, tmp_path, CommitNormalizerSpecialist(normalizer)
        )

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture", "security", "operations"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert error is None
        assert result is not None
        assert normalizer.provider_calls == 1
        assert normalizer.draft_calls == 3

    @pytest.mark.asyncio
    async def test_empty_destination_catalog_fails_before_running_specialists(
        self, tmp_path
    ):
        git = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
        git.ensure_repository()
        specialist = ScriptedSpecialist()
        service, repository = build_multi_document_service(git, tmp_path, specialist)

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture",),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert result is None
        assert error is not None
        assert error.code == "AREA_NOT_CONFIGURED"
        assert specialist.calls == []
        stored = repository.rows["7:op-1"]
        assert stored.status == COMMIT_FAILED
        assert stored.failure_code == "AREA_NOT_CONFIGURED"
        assert stored.documents == ()
        assert stored.clarification is None

    @pytest.mark.asyncio
    async def test_a_pre_coordinator_failure_is_persisted_as_failed(
        self, tmp_path, monkeypatch
    ):
        git = build_promotion_git(tmp_path)
        service, repository = build_multi_document_service(
            git, tmp_path, ScriptedSpecialist()
        )

        def unavailable():
            raise RuntimeError("the repository is unavailable")

        monkeypatch.setattr(service, "_git_service", unavailable)

        result, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("architecture",),
            user_id=7,
            operation_id="op-1",
            db=None,
        )

        assert result is None
        assert error is not None
        assert error.code == "COMMIT_PREPARATION_FAILED"
        stored = repository.rows["7:op-1"]
        assert stored.status == COMMIT_FAILED
        assert stored.failure_code == "COMMIT_PREPARATION_FAILED"
        assert stored.documents == ()
        assert stored.clarification is None

    @pytest.mark.asyncio
    async def test_link_heading_follows_the_user_locale(self, tmp_path):
        localised_service, _repository = build_multi_document_service(
            build_promotion_git(tmp_path / "es"),
            tmp_path / "es",
            TwoPerspectiveSpecialist(),
        )
        english_service, _repository = build_multi_document_service(
            build_promotion_git(tmp_path / "en"),
            tmp_path / "en",
            TwoPerspectiveSpecialist(),
        )

        localised, localised_error = await localised_service.prepare_documents(
            ORIGINAL,
            perspectives=("definition", "decision"),
            user_id=7,
            operation_id="op-1",
            locale="es",
            db=None,
        )
        english, english_error = await english_service.prepare_documents(
            ORIGINAL,
            perspectives=("definition", "decision"),
            user_id=7,
            operation_id="op-1",
            locale="en",
            db=None,
        )

        assert localised_error is None
        assert english_error is None
        for document in localised.documents:
            assert "## Documentos relacionados" in document.content
            assert "## Related documents" not in document.content
        for document in english.documents:
            assert "## Related documents" in document.content
            assert "## Documentos relacionados" not in document.content


class TestMultiDocumentDecision:
    async def prepare(self, tmp_path, specialist):
        git = build_promotion_git(tmp_path)
        service, repository = build_multi_document_service(
            git, tmp_path, specialist
        )
        prepared, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("definition", "decision"),
            user_id=7,
            operation_id="op-1",
            db=None,
        )
        assert error is None
        return git, service, repository, prepared

    @pytest.mark.asyncio
    async def test_approval_commits_all_documents_in_one_sha(self, tmp_path):
        git, service, _repository, prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        head = git.head_commit()

        approved, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is None
        assert approved.status == COMMIT_COMMITTED
        assert approved.commit_sha
        assert approved.commit_sha != head
        assert approved.commit_sha == git.head_commit()
        assert approved.decision is not None
        assert approved.decision.action == COMMIT_ACTION_APPROVE
        assert approved.decision.commit == approved.commit_sha
        assert all(
            document.commit == approved.commit_sha
            for document in approved.documents
        )
        assert all(
            document.status == COMMIT_COMMITTED
            for document in approved.documents
        )
        assert all(
            document.reference.startswith(document.path)
            for document in approved.documents
        )
        bundle = git.commit_bundle(approved.commit_sha)
        assert set(bundle.paths) == {
            document.path for document in prepared.documents
        }
        for document in prepared.documents:
            assert git.read(document.path) == document.content

    @pytest.mark.asyncio
    async def test_repeated_approval_returns_the_same_single_commit(self, tmp_path):
        git, service, _repository, _prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        first, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )
        assert error is None
        head = git.head_commit()
        commit_count = git._run("rev-list", "--count", "HEAD").stdout.strip()

        second, second_error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert second_error is None
        assert second.commit_sha == first.commit_sha
        assert second.decision == first.decision
        assert git.head_commit() == head
        assert (
            git._run("rev-list", "--count", "HEAD").stdout.strip()
            == commit_count
        )

    @pytest.mark.asyncio
    async def test_approval_recovers_a_commit_written_before_the_trace(
        self, tmp_path
    ):
        git, service, _repository, prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        for document in prepared.documents:
            git.write_atomic(document.path, document.content)
        recovered = git.commit(
            [document.path for document in prepared.documents],
            "Recovered bundle",
            CommitContext(
                user_id=7,
                user_label="7",
                operation_id="op-1",
                source="knowledge-commit",
            ),
        )
        commit_count = git._run("rev-list", "--count", "HEAD").stdout.strip()

        approved, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is None
        assert approved.commit_sha == recovered.commit
        assert approved.status == COMMIT_COMMITTED
        assert all(
            document.commit == recovered.commit
            for document in approved.documents
        )
        assert git.head_commit() == recovered.commit
        assert (
            git._run("rev-list", "--count", "HEAD").stdout.strip()
            == commit_count
        )

    @pytest.mark.asyncio
    async def test_a_validation_failure_writes_nothing(self, tmp_path):
        git, service, repository, prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        row = repository.rows["7:op-1"]
        invalid = row.documents[0].model_copy(
            update={"content": "# Sin frontmatter\n"}
        )
        repository.rows["7:op-1"] = replace(
            row, documents=(invalid, *row.documents[1:])
        )
        head = git.head_commit()

        approved, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert approved is None
        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        stored = repository.rows["7:op-1"]
        assert stored.status == COMMIT_READY
        assert stored.failure_code == "VALIDATION_FAILED"
        assert git.head_commit() == head
        for document in prepared.documents:
            assert not git.exists(document.path)

    @pytest.mark.asyncio
    async def test_a_write_failure_restores_files_and_confirms_nothing(
        self, tmp_path, monkeypatch
    ):
        git, service, repository, prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        head = git.head_commit()
        original_stage = git.stage

        def failing_commit(paths, message, context, expected_head=None):
            original_stage(paths)
            raise RuntimeError("write failed after staging")

        monkeypatch.setattr(git, "commit", failing_commit)

        approved, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert approved is None
        assert error is not None
        assert error.code == "COMMIT_FAILED"
        stored = repository.rows["7:op-1"]
        assert stored.status == COMMIT_READY
        assert stored.failure_code == "COMMIT_FAILED"
        assert stored.documents == prepared.documents
        assert git.head_commit() == head
        for document in prepared.documents:
            assert not git.exists(document.path)
        assert git._run("diff", "--cached", "--name-only").stdout.strip() == ""
        status = git._run("status", "--porcelain").stdout
        assert all(document.path not in status for document in prepared.documents)

    @pytest.mark.asyncio
    async def test_a_mid_set_write_failure_restores_and_allows_retry(
        self, tmp_path, monkeypatch
    ):
        git, service, repository, prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        head = git.head_commit()
        original_write = git.write_atomic
        calls = {"count": 0}

        def flaky_write(path, content):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("disk full")
            return original_write(path, content)

        monkeypatch.setattr(git, "write_atomic", flaky_write)

        approved, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert approved is None
        assert error is not None
        assert error.code == "COMMIT_FAILED"
        stored = repository.rows["7:op-1"]
        assert stored.status == COMMIT_READY
        assert stored.failure_code == "COMMIT_FAILED"
        assert git.head_commit() == head
        for document in prepared.documents:
            assert not git.exists(document.path)
        status = git._run("status", "--porcelain").stdout
        assert all(document.path not in status for document in prepared.documents)
        assert git._run("diff", "--cached", "--name-only").stdout.strip() == ""

        monkeypatch.setattr(git, "write_atomic", original_write)
        retried, retry_error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert retry_error is None
        assert retried.status == COMMIT_COMMITTED
        assert retried.commit_sha == git.head_commit()

    @pytest.mark.asyncio
    async def test_a_path_collision_is_a_conflict_and_never_overwrites(
        self, tmp_path
    ):
        git, service, _repository, prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        definition = next(
            document
            for document in prepared.documents
            if document.document_type == "definition"
        )
        git.write_atomic(definition.path, "# existing\n")
        collision = git.commit(
            [definition.path],
            "Existing collision",
            CommitContext(user_id=1, user_label="Test", operation_id="seed"),
        )

        approved, error = await service.approve(
            user_id=7, operation_id="op-1", db=None
        )

        assert approved is None
        assert error is not None
        assert error.code == "COMMIT_CONFLICT"
        assert git.head_commit() == collision.commit
        assert git.read(definition.path) == "# existing\n"
        decision = next(
            document
            for document in prepared.documents
            if document.document_type == "decision"
        )
        assert not git.exists(decision.path)

    @pytest.mark.asyncio
    async def test_continuation_resolves_an_area_clarification_in_place(
        self, tmp_path
    ):
        git, service, _repository, prepared = await self.prepare(
            tmp_path, OneInvalidAreaSpecialist()
        )
        assert prepared.status == COMMIT_NEEDS_CLARIFICATION
        assert prepared.clarification is not None
        invalid = next(
            document
            for document in prepared.documents
            if document.document_type == "decision"
        )
        definition = next(
            document
            for document in prepared.documents
            if document.document_type == "definition"
        )
        assert prepared.clarification.document_ids == (invalid.document_id,)
        head = git.head_commit()

        continued, error = await service.continue_documents(
            user_id=7,
            operation_id="op-1",
            clarifications=(
                DocumentClarificationChoice(
                    document_id=invalid.document_id,
                    document_type="decision",
                    area="sistemas",
                ),
            ),
            db=None,
        )

        assert error is None
        assert continued.status == COMMIT_READY
        assert continued.operation_id == "op-1"
        assert continued.clarification is None
        decision = next(
            document
            for document in continued.documents
            if document.document_type == "decision"
        )
        assert decision.area == "sistemas"
        assert decision.path == (
            "decisions/sistemas/adoptar-sqlite-para-vectores.md"
        )
        persisted_definition = next(
            document
            for document in continued.documents
            if document.document_type == "definition"
        )
        assert persisted_definition.document_id == definition.document_id
        assert persisted_definition.area == definition.area
        assert persisted_definition.path == definition.path
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_continuation_applies_a_type_choice_and_revalidates_content(
        self, tmp_path
    ):
        git = build_promotion_git(tmp_path)
        service, _repository = build_multi_document_service(
            git, tmp_path, WrongTypeSpecialist()
        )
        prepared, error = await service.prepare_documents(
            ORIGINAL,
            perspectives=("decision",),
            user_id=7,
            operation_id="op-1",
            db=None,
        )
        assert error is None
        assert prepared.status == COMMIT_NEEDS_CLARIFICATION
        document_id = prepared.documents[0].document_id
        head = git.head_commit()

        continued, error = await service.continue_documents(
            user_id=7,
            operation_id="op-1",
            clarifications=(
                DocumentClarificationChoice(
                    document_id=document_id,
                    document_type="report",
                    area="shared",
                ),
            ),
            db=None,
        )

        assert error is None
        assert continued.status == COMMIT_READY
        document = continued.documents[0]
        assert document.document_type == "report"
        assert document.category == "reports"
        assert document.area == "shared"
        assert "type: report" in document.content
        assert document.path == (
            "reports/shared/adoptar-sqlite-para-vectores.md"
        )
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_continuation_keeps_the_clarification_when_still_invalid(
        self, tmp_path
    ):
        git, service, _repository, prepared = await self.prepare(
            tmp_path, OneInvalidAreaSpecialist()
        )
        invalid = next(
            document
            for document in prepared.documents
            if document.document_type == "decision"
        )
        head = git.head_commit()

        continued, error = await service.continue_documents(
            user_id=7,
            operation_id="op-1",
            clarifications=(
                DocumentClarificationChoice(
                    document_id=invalid.document_id,
                    area="todavia-inexistente",
                ),
            ),
            db=None,
        )

        assert error is None
        assert continued.status == COMMIT_NEEDS_CLARIFICATION
        assert continued.clarification is not None
        assert invalid.document_id in continued.clarification.document_ids
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_continuation_rejects_an_unknown_document_id(self, tmp_path):
        git, service, _repository, _prepared = await self.prepare(
            tmp_path, OneInvalidAreaSpecialist()
        )
        head = git.head_commit()

        continued, error = await service.continue_documents(
            user_id=7,
            operation_id="op-1",
            clarifications=(
                DocumentClarificationChoice(
                    document_id="unknown", area="sistemas"
                ),
            ),
            db=None,
        )

        assert continued is None
        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert git.head_commit() == head

    @pytest.mark.asyncio
    async def test_rejecting_a_multi_document_operation_clears_pending_bodies(
        self, tmp_path
    ):
        git, service, repository, _prepared = await self.prepare(
            tmp_path, TwoPerspectiveSpecialist()
        )
        head = git.head_commit()

        rejected, error = await service.reject(
            user_id=7, operation_id="op-1", db=None
        )

        assert error is None
        assert rejected.status == COMMIT_REJECTED
        assert rejected.documents == ()
        assert rejected.content == ""
        assert rejected.decision is not None
        assert rejected.decision.action == COMMIT_ACTION_DECLINE
        assert repository.rows["7:op-1"].documents == ()
        assert git.head_commit() == head


class TestCommitErrorStatus:
    def test_commit_domain_errors_map_to_their_http_status(self):
        from src.api.utils.errors import STATUS_BY_CODE, api_error
        from src.modules.documents.errors import CommitFailedError
        from src.modules.knowledge.commit.exceptions import (
            AreaNotFoundError,
            CategoryNotPromotableError,
            SpecialistFailedError,
        )

        assert STATUS_BY_CODE["COMMIT_FAILED"] == 500
        assert STATUS_BY_CODE["SPECIALIST_FAILED"] == 502
        assert STATUS_BY_CODE["AREA_NOT_FOUND"] == 404
        assert STATUS_BY_CODE["CATEGORY_NOT_PROMOTABLE"] == 422
        assert api_error(CommitFailedError()).status_code == 500
        assert api_error(SpecialistFailedError()).status_code == 502
        assert api_error(AreaNotFoundError()).status_code == 404
        assert api_error(CategoryNotPromotableError()).status_code == 422

    def test_unregistered_domain_errors_fall_back_to_400(self):
        from core.lib.decorators.exceptions import BaseError
        from src.api.utils.errors import STATUS_BY_CODE, api_error
        from src.modules.ai.configuration import AIConfigurationError
        from src.modules.documents.errors import MergeConflictError, OkfValidationError
        from src.modules.knowledge.area.exceptions import AreaAlreadyExistsError
        from src.modules.workspaces.exceptions import WorkspaceError

        assert api_error(AIConfigurationError("bad config")).status_code == 400
        assert api_error(AreaAlreadyExistsError()).status_code == 400
        assert api_error(MergeConflictError()).status_code == 400
        assert api_error(OkfValidationError()).status_code == 400
        assert api_error(WorkspaceError()).status_code == 400
        assert api_error(BaseError(code="UNKNOWN_DOMAIN")).status_code == 400
        assert STATUS_BY_CODE["SYSTEM_ERROR"] == 500
        assert api_error(BaseError(code="SYSTEM_ERROR")).status_code == 500

    def test_layer_owned_errors_keep_their_declared_status(self):
        from src.api.utils.errors import STATUS_BY_CODE, api_error
        from src.modules.ai.errors import (
            InvalidProviderOutputError,
            ProviderTimeoutError,
            ProviderUnavailableError,
            RateLimitedError,
        )
        from src.modules.platforms.exceptions import (
            PlatformManifestNotFoundError,
            PlatformManifestVersionConflictError,
        )
        from src.modules.workspaces.extension.exceptions import (
            ManifestNotFoundError,
            UnsupportedDomainError,
        )

        layer_owned = {
            "PROVIDER_UNAVAILABLE": (ProviderUnavailableError, 503),
            "PROVIDER_TIMEOUT": (ProviderTimeoutError, 504),
            "INVALID_PROVIDER_OUTPUT": (InvalidProviderOutputError, 502),
            "RATE_LIMITED": (RateLimitedError, 429),
            "MANIFEST_NOT_FOUND": (PlatformManifestNotFoundError, 404),
            "MANIFEST_VERSION_CONFLICT": (
                PlatformManifestVersionConflictError,
                409,
            ),
            "UNSUPPORTED_DOMAIN": (UnsupportedDomainError, 404),
        }
        for code, (error_class, expected) in layer_owned.items():
            assert code not in STATUS_BY_CODE
            error = error_class()
            assert error.status_code == expected
            assert api_error(error).status_code == expected
        assert ManifestNotFoundError.status_code == 404
