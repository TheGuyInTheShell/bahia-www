"""Commit explícito de contenido a Knowledge.

El chat no elige ruta ni área. El flujo de commit normaliza el documento,
clasifica el tipo promocionable y el área entre las existentes, y guarda ese
snapshot como una operación con estado. Nada se escribe en Git hasta que la
persona aprueba: la aprobación escribe exactamente el documento preparado y el
rechazo lo conserva en la traza.
"""

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timezone

from core.config.settings import settings
from core.lib.debug import emit_test_trace, trace
from core.lib.decorators.exceptions import BaseError, ServiceResult, handle_service_errors
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...documents.areas import slugify_title
from ...documents.commit_index.coordinator import CommitCoordinator, MarkdownChange
from ...documents.errors import CommitFailedError
from ...documents.commit_index.pipeline import (
    KnowledgeMarkdownIndexer,
    NullCommitIndexer,
    NullMarkdownIndexer,
)
from ...documents.commit_index.services import CommitIndexService
from ...documents.constants import (
    CATEGORY_TYPES,
    PROMOTABLE_CATEGORIES,
    SCOPE_KNOWLEDGE,
)
from ...documents.git.locator import RepositoryLocator
from ...documents.git.schemas import CommitContext
from ...documents.git.services import GitService
from ...documents.index.services import IndexService
from ...documents.proposal.validation import OKFValidationIssue, ValidationService
from ...documents.search.services import read_frontmatter, stable_reference
from ...ai.errors import InvalidProviderOutputError
from ...ai.normalizer.services import CommitNormalizerService
from ..document.services import KnowledgeDocumentService
from ..embedding.services import KnowledgeEmbeddingService
from ..area.services import KnowledgeAreaService
from ..exceptions import ValidationFailedError
from .classifier import KnowledgeCommitClassifier
from .evidence import PromotionEvidenceService
from .constants import (
    ARTIFACT_TYPE,
    COMMIT_ACTION_APPROVE,
    COMMIT_ACTION_DECLINE,
    COMMIT_COMMITTED,
    COMMIT_FAILED,
    COMMIT_NEEDS_CLARIFICATION,
    COMMIT_READY,
    COMMIT_REJECTED,
    COMMIT_STAGE_FAILED,
    COMMIT_STAGE_INDEXED,
    COMMIT_STAGE_PREPARED,
    PROMOTABLE_TYPES,
)
from .exceptions import (
    AreaNotFoundError,
    AreaUnconfiguredError,
    CategoryNotPromotableError,
    CommitAlreadyCommittedError,
    CommitConflictError,
    CommitNotPreparedError,
    CommitOperationNotFoundError,
    CommitPreparationFailedError,
)
from .repository import KnowledgeCommitOperationRepository
from .schemas import (
    AreaChoice,
    CommitCheckpoint,
    CommitDecision,
    CommitJournal,
    CommitOperationState,
    DocumentClarificationChoice,
    KnowledgeCommitPreparation,
    KnowledgeCommitResult,
)
from .specialists import (
    DEFAULT_SPECIALIST,
    CommitNormalizerSpecialist,
    CommitSpecialistCoordinator,
    SpecialistTask,
)

#: Llamadas al modelo en total, incluida la normalización inicial.
MAX_NORMALIZATION_ATTEMPTS = 3

#: Proporción mínima del contenido que una corrección debe conservar.
#: Una reparación de formato solo añade delimitadores y metadatos, así que
#: perder texto significa que el modelo reescribió o truncó el documento.
PRESERVATION_RATIO = 0.8


def _perspective_key(value: str) -> str:
    """Compara perspectivas sin depender de caso, acentos ni espacios."""
    normalized = unicodedata.normalize("NFKD", value)
    without_marks = "".join(
        char for char in normalized if unicodedata.category(char) != "Mn"
    )
    return " ".join(without_marks.casefold().split())


def _content_weight(text: str) -> int:
    """Caracteres con contenido: ignora espacios, saltos y marcas de formato."""
    return len("".join(text.split()))


_FRONTMATTER_PATTERN = re.compile(r"^---\s*\n.*?\n---[ \t]*(?:\n|$)", re.DOTALL)


def _category_for_type(document_type: str) -> str:
    for category, candidate_type in CATEGORY_TYPES.items():
        if candidate_type == document_type:
            return category
    return ""


def _is_media_manifest(content: str) -> bool:
    """¿El documento es el manifiesto Markdown de un recurso no textual?

    Un manifiesto declara un ``resource`` en su frontmatter; el binario no
    vive en el corpus. El tipo ``artifact`` queda reservado a esos documentos.
    """
    return bool(str(read_frontmatter(content).get("resource", "")).strip())


_TYPE_FIELD = re.compile(r"^type:.*$", re.MULTILINE)


def _with_document_type(content: str, document_type: str) -> str:
    """Ajusta el ``type`` del frontmatter al que clasificó JEV."""
    match = _FRONTMATTER_PATTERN.match(content)
    if not match:
        return content
    head = _TYPE_FIELD.sub(f"type: {document_type}", content[: match.end()], count=1)
    return head + content[match.end() :]


@Repositories(KnowledgeCommitOperationRepository)
@Services(
    KnowledgeDocumentService,
    KnowledgeEmbeddingService,
    CommitNormalizerService,
    KnowledgeAreaService,
)
class KnowledgeCommitService(Service):
    """Resuelve el destino y confirma un documento en Knowledge."""

    KnowledgeDocumentService: KnowledgeDocumentService
    KnowledgeEmbeddingService: KnowledgeEmbeddingService
    CommitNormalizerService: CommitNormalizerService
    KnowledgeAreaService: KnowledgeAreaService
    KnowledgeCommitOperationRepository: KnowledgeCommitOperationRepository

    def __init__(
        self,
        git: GitService | None = None,
        locator: RepositoryLocator | None = None,
        classifier: KnowledgeCommitClassifier | None = None,
        coordinator: CommitSpecialistCoordinator | None = None,
    ) -> None:
        super().__init__()
        self._git = git
        self._locator = locator or RepositoryLocator()
        self._classifier = classifier or KnowledgeCommitClassifier()
        self._documents_coordinator = coordinator

    def _documents_coordinator_service(self) -> CommitSpecialistCoordinator:
        """Coordinador inyectado o el que reutiliza el normalizador configurado."""
        if self._documents_coordinator is None:
            normalizer = getattr(self, "CommitNormalizerService", None)
            if normalizer is None:
                from core.lib.register.container import resolve

                normalizer = resolve(CommitNormalizerService)
            self._documents_coordinator = CommitSpecialistCoordinator(
                specialists={
                    DEFAULT_SPECIALIST: CommitNormalizerSpecialist(normalizer)
                },
                evidence=PromotionEvidenceService(),
            )
        return self._documents_coordinator

    def _coordinator(self, git: GitService, db) -> CommitCoordinator:
        """Coordina commit e índices; sin base solo se confirma Git."""
        if db is None:
            return CommitCoordinator(
                git=git,
                markdown_indexer=NullMarkdownIndexer(),
                commit_indexer=NullCommitIndexer(),
            )
        documents = getattr(self, "KnowledgeDocumentService", None)
        embeddings = getattr(self, "KnowledgeEmbeddingService", None)
        areas = getattr(self, "KnowledgeAreaService", None)
        if documents is None or embeddings is None or areas is None:
            from core.lib.register.container import resolve

            documents = documents or resolve(KnowledgeDocumentService)
            embeddings = embeddings or resolve(KnowledgeEmbeddingService)
            areas = areas or resolve(KnowledgeAreaService)

        async def area_for_path(path: str, db) -> int | None:
            """Área del corpus a la que pertenece ``{category}/{area}/...``."""
            parts = path.split("/")
            if len(parts) < 3:
                return None
            area, error = await areas.get_area_by_slug(parts[0], parts[1], db=db)
            if error or area is None:
                return None
            return area.id

        return CommitCoordinator(
            git=git,
            markdown_indexer=KnowledgeMarkdownIndexer(
                IndexService(git), documents, embeddings, area_for_path
            ),
            commit_indexer=CommitIndexService(),
        )

    def _git_service(self) -> GitService:
        if self._git is not None:
            return self._git
        root = self._locator.resolve(self._locator.knowledge_ref())
        git = GitService(root, repo_id=self._locator.knowledge_ref())
        git.ensure_repository()
        return git

    def _area_choices(self, git: GitService, category: str) -> tuple[AreaChoice, ...]:
        """Áreas existentes de la categoría, con el alcance de su índice."""
        choices: list[AreaChoice] = []
        for path in git.list_documents(category):
            parts = path.split("/")
            if len(parts) != 3 or parts[2] != "index.md":
                continue
            fields = read_frontmatter(git.read(path))
            if fields.get("type") != CATEGORY_TYPES[category]:
                continue
            choices.append(
                AreaChoice(
                    category=category,
                    area=parts[1],
                    description=(
                        fields.get("description", "") or fields.get("title", "")
                    ),
                )
            )
        choices.sort(key=lambda choice: choice.area)
        return tuple(choices)

    def _destinations(self, git: GitService) -> tuple[AreaChoice, ...]:
        """Catálogo actual de áreas autorizadas para documentos promocionables."""
        return tuple(
            choice
            for category in PROMOTABLE_CATEGORIES
            for choice in self._area_choices(git, category)
        )

    def _unique_path(self, git: GitService, path: str) -> str:
        if not git.exists(path):
            return path
        stem, _, suffix = path.rpartition(".")
        index = 2
        candidate = f"{stem}-{index}.{suffix}"
        while git.exists(candidate):
            index += 1
            candidate = f"{stem}-{index}.{suffix}"
        return candidate

    def _clarification(
        self,
        *,
        normalized: bool,
        model: str,
        document: str,
        document_type: str,
        category: str,
        needs: str,
        type_confidence: float = 0.0,
        area_confidence: float = 0.0,
        type_choices: tuple[str, ...] = (),
        area_choices: tuple[AreaChoice, ...] = (),
    ) -> KnowledgeCommitPreparation:
        emit_test_trace(
            "commit.clarification",
            needs=needs,
            document_type=document_type,
            category=category,
            type_confidence=type_confidence,
            area_confidence=area_confidence,
            type_choices=list(type_choices),
            area_choices=[choice.area for choice in area_choices],
        )
        return KnowledgeCommitPreparation(
            content=document,
            normalized=normalized,
            model=model,
            status=COMMIT_NEEDS_CLARIFICATION,
            needs=needs,
            category=category,
            area="",
            document_type=document_type,
            type_confidence=type_confidence,
            area_confidence=area_confidence,
            type_choices=type_choices,
            area_choices=area_choices,
            message=(
                "The document type needs clarification."
                if needs == "type"
                else "The Knowledge area needs clarification."
            ),
        )

    @handle_service_errors
    async def prepare(
        self,
        content: str,
        *,
        document_type: str | None = None,
        area: str | None = None,
        locale: str = "",
        db=None,
        cache=None,
    ) -> ServiceResult[KnowledgeCommitPreparation]:
        """Normaliza el documento y clasifica su destino antes de escribir.

        El modelo configurado reescribe solo la estructura. Después JEV
        clasifica el tipo entre los promocionables y el área entre las que
        existen en esa categoría. Una certeza por debajo de
        ``CLASSIFIER_MIN_CONFIDENCE`` no escribe: devuelve las opciones para
        que la persona aclare el destino.
        """
        if not content.strip():
            return None, ValidationFailedError("The document is empty.")

        trace(
            "commit.prepare.request",
            has_type=document_type is not None,
            has_area=area is not None,
            content_chars=len(content),
        )
        normalization, error = await self.CommitNormalizerService.normalize(
            content, allowed_types=PROMOTABLE_TYPES, db=db, cache=cache
        )
        if error:
            trace(
                "commit.prepare.failed",
                stage="normalize",
                code=getattr(error, "code", ""),
            )
            emit_test_trace(
                "commit.prepare.failed",
                stage="normalize",
                code=getattr(error, "code", ""),
            )
            return None, error

        git = self._git_service()
        validator = ValidationService(git)
        attempts = 1
        issues = validator.validate_okf_detailed(normalization.content)
        baseline = _content_weight(normalization.content)

        while issues and normalization.applied and attempts < MAX_NORMALIZATION_ATTEMPTS:
            normalization, error = await self.CommitNormalizerService.normalize(
                content,
                previous=normalization.content,
                issues=[issue.as_dict() for issue in issues],
                allowed_types=PROMOTABLE_TYPES,
                db=db,
                cache=cache,
            )
            if error:
                return None, error
            attempts += 1
            issues = validator.validate_okf_detailed(normalization.content)
            if _content_weight(normalization.content) < baseline * PRESERVATION_RATIO:
                issues = [
                    *issues,
                    OKFValidationIssue(
                        code="okf_content_lost",
                        expected=(
                            f"at least {int(PRESERVATION_RATIO * 100)}% of the "
                            "first document's content"
                        ),
                        actual=f"{_content_weight(normalization.content)} characters",
                    ),
                ]
                break

        emit_test_trace(
            "commit.validation.result",
            attempt=attempts,
            applied=normalization.applied,
            model=normalization.model,
            issue_codes=[issue.code for issue in issues],
            issues=[issue.as_dict() for issue in issues],
        )
        if issues:
            trace(
                "commit.prepare.normalized",
                applied=normalization.applied,
                model=normalization.model,
                attempts=attempts,
                issue_codes=[issue.code for issue in issues],
            )
            emit_test_trace(
                "commit.prepare.failed",
                stage="validation",
                code=ValidationFailedError.code,
                issue_codes=[issue.code for issue in issues],
            )
            return None, ValidationFailedError(
                "The document does not satisfy OKF: "
                + ", ".join(issue.reason for issue in issues),
                details={
                    "attempts": attempts,
                    "validation_errors": [issue.as_dict() for issue in issues],
                },
            )

        trace(
            "commit.prepare.normalized",
            applied=normalization.applied,
            model=normalization.model,
            attempts=attempts,
            issue_codes=[],
        )
        return await self._destine(
            normalization.content,
            normalized=normalization.applied,
            model=normalization.model,
            document_type=document_type,
            area=area,
            locale=locale,
            db=db,
            cache=cache,
        )

    def _type_choices(self, document: str) -> tuple[str, ...]:
        """Catálogo de tipos: ``artifact`` solo para manifiestos de medios."""
        if _is_media_manifest(document):
            return PROMOTABLE_TYPES
        return tuple(
            candidate for candidate in PROMOTABLE_TYPES if candidate != ARTIFACT_TYPE
        )

    async def _destine(
        self,
        document: str,
        *,
        normalized: bool,
        model: str,
        document_type: str | None,
        area: str | None,
        locale: str = "",
        db=None,
        cache=None,
    ) -> ServiceResult[KnowledgeCommitPreparation]:
        """Clasifica tipo y área sobre un documento ya normalizado.

        Una certeza por debajo de ``CLASSIFIER_MIN_CONFIDENCE`` no elige:
        devuelve las opciones para que la persona aclare el destino.
        """
        git = self._git_service()
        type_choices = self._type_choices(document)

        if document_type is not None:
            if document_type not in PROMOTABLE_TYPES:
                return None, ValidationFailedError(
                    "The requested type is not promotable."
                )
            if document_type == ARTIFACT_TYPE and not _is_media_manifest(document):
                return None, ValidationFailedError(
                    "The artifact type is reserved for manifests of non-text "
                    "resources."
                )
            chosen_type = document_type
            type_confidence = 1.0
            trace(
                "commit.prepare.type",
                source="request",
                choice=chosen_type,
                confidence=type_confidence,
            )
            emit_test_trace(
                "commit.classifier.type",
                source="request",
                choice=chosen_type,
                confidence=type_confidence,
                clarification=False,
                choices=list(type_choices),
            )
        else:
            type_result = await self._classifier.classify_type(
                document,
                types=type_choices,
                locale=locale,
                db=db,
                cache=cache,
            )
            if type_result.choice not in type_choices:
                raise InvalidProviderOutputError(
                    "The classifier chose a type outside the promotable catalog."
                )
            if type_result.confidence < settings.CLASSIFIER_MIN_CONFIDENCE:
                trace(
                    "commit.prepare.type",
                    source="classifier",
                    choice=type_result.choice,
                    confidence=type_result.confidence,
                    clarification=True,
                )
                emit_test_trace(
                    "commit.classifier.type",
                    source="classifier",
                    choice=type_result.choice,
                    confidence=type_result.confidence,
                    clarification=True,
                    choices=list(type_choices),
                )
                return (
                    self._clarification(
                        normalized=normalized,
                        model=model,
                        document=document,
                        document_type="",
                        category="",
                        needs="type",
                        type_confidence=type_result.confidence,
                        type_choices=type_choices,
                    ),
                    None,
                )
            chosen_type = type_result.choice
            type_confidence = type_result.confidence
            trace(
                "commit.prepare.type",
                source="classifier",
                choice=chosen_type,
                confidence=type_confidence,
                clarification=False,
            )
            emit_test_trace(
                "commit.classifier.type",
                source="classifier",
                choice=chosen_type,
                confidence=type_confidence,
                clarification=False,
                choices=list(type_choices),
            )

        category = _category_for_type(chosen_type)
        if not category or category not in PROMOTABLE_CATEGORIES:
            return None, CategoryNotPromotableError()

        document = _with_document_type(document, chosen_type)
        if read_frontmatter(document).get("type") != chosen_type:
            return None, ValidationFailedError(
                "The document type could not be applied to the document."
            )
        choices = self._area_choices(git, category)

        if area is not None:
            if area not in {choice.area for choice in choices}:
                return None, ValidationFailedError(
                    "The requested area does not belong to the classified category."
                )
            chosen_area = area
            area_confidence = 1.0
            trace(
                "commit.prepare.area",
                source="request",
                choice=chosen_area,
                confidence=area_confidence,
            )
            emit_test_trace(
                "commit.classifier.area",
                source="request",
                choice=chosen_area,
                confidence=area_confidence,
                clarification=False,
                choices=[choice.area for choice in choices],
            )
        else:
            if not choices:
                trace("commit.prepare.area", source="classifier", unconfigured=True)
                emit_test_trace(
                    "commit.classifier.area",
                    source="classifier",
                    choice="",
                    confidence=0.0,
                    unconfigured=True,
                    choices=[],
                )
                return None, AreaUnconfiguredError()
            area_result = await self._classifier.classify_area(
                document,
                category=category,
                areas=choices,
                locale=locale,
                db=db,
                cache=cache,
            )
            if area_result.choice not in {choice.area for choice in choices}:
                raise InvalidProviderOutputError(
                    "The classifier chose an area outside the supplied catalog."
                )
            if area_result.confidence < settings.CLASSIFIER_MIN_CONFIDENCE:
                trace(
                    "commit.prepare.area",
                    source="classifier",
                    choice=area_result.choice,
                    confidence=area_result.confidence,
                    clarification=True,
                )
                emit_test_trace(
                    "commit.classifier.area",
                    source="classifier",
                    choice=area_result.choice,
                    confidence=area_result.confidence,
                    clarification=True,
                    choices=[choice.area for choice in choices],
                )
                return (
                    self._clarification(
                        normalized=normalized,
                        model=model,
                        document=document,
                        document_type=chosen_type,
                        category=category,
                        needs="area",
                        type_confidence=type_confidence,
                        area_confidence=area_result.confidence,
                        area_choices=choices,
                    ),
                    None,
                )
            chosen_area = area_result.choice
            area_confidence = area_result.confidence
            trace(
                "commit.prepare.area",
                source="classifier",
                choice=chosen_area,
                confidence=area_confidence,
                clarification=False,
            )
            emit_test_trace(
                "commit.classifier.area",
                source="classifier",
                choice=chosen_area,
                confidence=area_confidence,
                clarification=False,
                choices=[choice.area for choice in choices],
            )

        trace(
            "commit.prepare.ready",
            category=category,
            area=chosen_area,
            document_type=chosen_type,
        )
        emit_test_trace(
            "commit.prepared",
            status=COMMIT_READY,
            document_type=chosen_type,
            category=category,
            area=chosen_area,
            type_confidence=type_confidence,
            area_confidence=area_confidence,
            normalized=normalized,
            model=model,
            document_chars=len(document),
        )
        return (
            KnowledgeCommitPreparation(
                content=document,
                normalized=normalized,
                model=model,
                status=COMMIT_READY,
                category=category,
                area=chosen_area,
                document_type=chosen_type,
                type_confidence=type_confidence,
                area_confidence=area_confidence,
                area_choices=choices,
            ),
            None,
        )

    @handle_service_errors
    async def prepare_documents(
        self,
        content: str,
        *,
        perspectives: Sequence[str],
        user_id: int,
        operation_id: str,
        locale: str = "",
        db=None,
        cache=None,
    ) -> ServiceResult[CommitOperationState]:
        """Crea o continúa una operación multi-documento, sin escribir en Git.

        Los especialistas redactan cada perspectiva en cadena y cada paso
        completado se persiste como checkpoint. Si un paso falla no se publica
        nada y la operación conserva los checkpoints para reanudarse. Lo que
        sigue inválido tras la única rectificación vuelve como aclaración.
        """
        if not content.strip():
            return None, ValidationFailedError("The document is empty.")

        cleaned = tuple(
            perspective.strip()
            for perspective in perspectives
            if isinstance(perspective, str) and perspective.strip()
        )
        if not cleaned:
            return None, ValidationFailedError(
                "The promotion needs at least one perspective."
            )
        keys = [_perspective_key(perspective) for perspective in cleaned]
        if len(set(keys)) != len(keys):
            return None, ValidationFailedError(
                "The promotion contains duplicate perspectives."
            )
        tasks = tuple(
            SpecialistTask(perspective=perspective)
            for perspective in cleaned
        )

        row = await self._operation(user_id, operation_id, db)
        if row is None:
            row = await self.KnowledgeCommitOperationRepository.create(
                user_id, operation_id, content, db=db
            )
            if row is None:
                return None, CommitOperationNotFoundError()
        elif row.status in (COMMIT_COMMITTED, COMMIT_REJECTED):
            return row, None
        elif row.content != content:
            return None, CommitConflictError()
        elif row.status == COMMIT_READY and row.documents:
            return row, None

        checkpoints: list[CommitCheckpoint] = list(row.checkpoints)

        async def persist_checkpoint(checkpoint: CommitCheckpoint) -> None:
            """Conserva cada paso completado antes de continuar la cadena."""
            checkpoints.append(checkpoint)
            await self.KnowledgeCommitOperationRepository.update(
                row.id,
                {"checkpoints": tuple(checkpoints)},
                db=db,
            )

        try:
            git = self._git_service()
            destinations = self._destinations(git)
            if not destinations:
                raise AreaUnconfiguredError()
            snapshot = await self._documents_coordinator_service().prepare(
                source=content,
                tasks=tasks,
                destinations=destinations,
                git=git,
                types=PROMOTABLE_TYPES,
                locale=locale,
                db=db,
                cache=cache,
                checkpoints=row.checkpoints,
                on_checkpoint=persist_checkpoint,
            )
        except BaseError as error:
            await self._mark_preparation_failed(row.id, error.code, db)
            return None, error
        except Exception as error:
            await self._mark_preparation_failed(
                row.id, CommitPreparationFailedError.code, db
            )
            return None, CommitPreparationFailedError(str(error))

        emit_test_trace(
            "commit.prepared",
            status=(
                COMMIT_NEEDS_CLARIFICATION
                if snapshot.clarification
                else COMMIT_READY
            ),
            documents=[
                {
                    "document_id": document.document_id,
                    "perspective": document.perspective,
                    "document_type": document.document_type,
                    "category": document.category,
                    "area": document.area,
                    "path": document.path,
                    "status": document.status,
                    "rectification_status": document.rectification_status,
                }
                for document in snapshot.documents
            ],
            clarification_document_ids=(
                list(snapshot.clarification.document_ids)
                if snapshot.clarification
                else []
            ),
            clarification_needs=(
                snapshot.clarification.needs if snapshot.clarification else ""
            ),
            checkpoint_count=len(snapshot.checkpoints),
        )

        updated = await self.KnowledgeCommitOperationRepository.update(
            row.id,
            {
                "status": (
                    COMMIT_NEEDS_CLARIFICATION
                    if snapshot.clarification
                    else COMMIT_READY
                ),
                "needs": (
                    snapshot.clarification.needs
                    if snapshot.clarification
                    else ""
                ),
                # La aprobación multi-documento se resuelve desde ``documents``;
                # el atajo de un solo documento no se deja consumible.
                "prepared_content": "",
                "document_type": "",
                "category": "",
                "area": "",
                "type_confidence": 0.0,
                "area_confidence": 0.0,
                "normalized": False,
                "model": "",
                "failure_code": "",
                "stage": snapshot.stage,
                "documents": snapshot.documents,
                "checkpoints": snapshot.checkpoints,
                "clarification": snapshot.clarification,
                "decision": None,
                "journal": CommitJournal(
                    action="prepare",
                    stage=snapshot.stage or COMMIT_STAGE_PREPARED,
                    at=datetime.now(timezone.utc).isoformat(),
                ),
            },
            db=db,
        )
        if updated is None:
            return None, CommitOperationNotFoundError()
        return updated, None

    @handle_service_errors
    async def continue_documents(
        self,
        *,
        user_id: int,
        operation_id: str,
        clarifications: Sequence[DocumentClarificationChoice],
        locale: str = "",
        db=None,
    ) -> ServiceResult[CommitOperationState]:
        """Aplica una aclaración humana al snapshot, sin escribir en Git.

        Solo cambia el tipo o el área de los documentos referenciados. Después
        revalida el conjunto completo contra el catálogo actual; lo que siga
        inválido vuelve como aclaración pendiente.
        """
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            return None, CommitOperationNotFoundError()
        if row.status in (COMMIT_COMMITTED, COMMIT_REJECTED):
            return row, None
        if not row.documents:
            return None, CommitNotPreparedError()
        if not clarifications:
            return None, ValidationFailedError(
                "The clarification did not reference any document."
            )

        choices = {choice.document_id: choice for choice in clarifications}
        unknown = set(choices) - {
            document.document_id for document in row.documents
        }
        if unknown:
            return None, ValidationFailedError(
                "The clarification references a document outside the operation.",
                details={"document_ids": sorted(unknown)},
            )

        updated_documents = []
        for document in row.documents:
            choice = choices.get(document.document_id)
            if choice is None:
                updated_documents.append(document)
                continue
            chosen_type = (
                choice.document_type or document.document_type
            ).strip()
            content = document.content
            if chosen_type:
                # El tipo elegido es autoridad del backend: el cuerpo debe
                # declararlo aunque el borrador anterior dijera otra cosa.
                content = _with_document_type(content, chosen_type)
            updated_documents.append(
                document.model_copy(
                    update={
                        "content": content,
                        "document_type": chosen_type,
                        "category": _category_for_type(chosen_type),
                        "area": (choice.area or document.area).strip(),
                    }
                )
            )

        git = self._git_service()
        destinations = self._destinations(git)
        if not destinations:
            return None, AreaUnconfiguredError()

        snapshot = self._documents_coordinator_service().revalidate(
            updated_documents,
            destinations=destinations,
            git=git,
            types=PROMOTABLE_TYPES,
            locale=locale,
        )
        updated = await self.KnowledgeCommitOperationRepository.update(
            row.id,
            {
                "status": (
                    COMMIT_NEEDS_CLARIFICATION
                    if snapshot.clarification
                    else COMMIT_READY
                ),
                "needs": (
                    snapshot.clarification.needs
                    if snapshot.clarification
                    else ""
                ),
                "documents": snapshot.documents,
                "clarification": snapshot.clarification,
                "decision": None,
                "failure_code": "",
            },
            db=db,
        )
        if updated is None:
            return None, CommitOperationNotFoundError()
        return updated, None

    @handle_service_errors
    async def list_commit_types(self) -> ServiceResult[tuple[str, ...]]:
        """Tipos OKF que el commit explícito acepta en Knowledge."""
        return PROMOTABLE_TYPES, None

    # --- Operación de commit con estado --------------------------------------

    async def _operation(self, user_id: int, operation_id: str, db):
        return await self.KnowledgeCommitOperationRepository.get_by_operation_id(
            user_id, operation_id, db=db
        )

    async def _mark_preparation_failed(
        self, row_id: int, failure_code: str, db
    ) -> None:
        """Deja la operación fallida y auditable, sin snapshot parcial.

        Los checkpoints de los pasos ya completados se conservan para que la
        operación pueda reanudarse con el mismo identificador.
        """
        await self.KnowledgeCommitOperationRepository.update(
            row_id,
            {
                "status": COMMIT_FAILED,
                "needs": "",
                "prepared_content": "",
                "document_type": "",
                "category": "",
                "area": "",
                "type_confidence": 0.0,
                "area_confidence": 0.0,
                "failure_code": failure_code,
                "stage": COMMIT_STAGE_FAILED,
                "documents": (),
                "clarification": None,
            },
            db=db,
        )

    def _stored_outcome(self, row: CommitOperationState) -> KnowledgeCommitPreparation:
        """Preparación reconstruida desde la traza persistida."""
        content = row.prepared_content or row.content
        reference = (
            stable_reference(
                row.path, hashlib.sha256(content.encode("utf-8")).hexdigest()
            )
            if row.path
            else ""
        )
        return KnowledgeCommitPreparation(
            content=content,
            normalized=row.normalized,
            model=row.model,
            status=row.status,
            category=row.category,
            area=row.area,
            document_type=row.document_type,
            needs=row.needs,
            type_confidence=row.type_confidence,
            area_confidence=row.area_confidence,
            operation_id=row.operation_id,
            path=row.path,
            commit=row.commit_sha,
            reference=reference,
            message=(
                "The commit was rejected." if row.status == COMMIT_REJECTED else ""
            ),
        )

    async def _store(
        self,
        row: CommitOperationState,
        preparation: KnowledgeCommitPreparation,
        db,
    ) -> KnowledgeCommitPreparation:
        """Persiste el snapshot y devuelve la preparación con su operación."""
        await self.KnowledgeCommitOperationRepository.update(
            row.id,
            {
                "status": preparation.status,
                "needs": preparation.needs,
                "prepared_content": preparation.content,
                "document_type": preparation.document_type,
                "category": preparation.category,
                "area": preparation.area,
                "type_confidence": preparation.type_confidence,
                "area_confidence": preparation.area_confidence,
                "normalized": preparation.normalized,
                "model": preparation.model,
                "failure_code": "",
            },
            db=db,
        )
        return replace(preparation, operation_id=row.operation_id)

    @handle_service_errors
    async def start(
        self,
        content: str,
        *,
        user_id: int,
        operation_id: str,
        document_type: str | None = None,
        area: str | None = None,
        locale: str = "",
        db=None,
        cache=None,
    ) -> ServiceResult[KnowledgeCommitPreparation]:
        """Abre o continúa la operación de commit, sin escribir en Git.

        La primera llamada normaliza y clasifica. Una aclaración reutiliza el
        documento preparado y solo vuelve a clasificar con la elección.
        """
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            if not content.strip():
                return None, ValidationFailedError("The document is empty.")
            row = await self.KnowledgeCommitOperationRepository.create(
                user_id, operation_id, content, db=db
            )
            if row is None:
                return None, CommitOperationNotFoundError()
        elif row.status in (COMMIT_COMMITTED, COMMIT_REJECTED):
            # Un estado terminal no se reabre: se devuelve la traza persistida.
            return self._stored_outcome(row), None
        elif row.content != content:
            return None, CommitConflictError()
        elif row.status == COMMIT_READY:
            return self._stored_outcome(row), None

        if row.status == COMMIT_NEEDS_CLARIFICATION and row.prepared_content:
            preparation, error = await self._destine(
                row.prepared_content,
                normalized=row.normalized,
                model=row.model,
                document_type=document_type,
                area=area,
                locale=locale,
                db=db,
                cache=cache,
            )
        else:
            preparation, error = await self.prepare(
                content,
                document_type=document_type,
                area=area,
                locale=locale,
                db=db,
                cache=cache,
            )
        if error:
            await self.KnowledgeCommitOperationRepository.update(
                row.id,
                {"status": COMMIT_FAILED, "failure_code": getattr(error, "code", "")},
                db=db,
            )
            return None, error
        if preparation is None:
            return None, CommitPreparationFailedError()
        return await self._store(row, preparation, db), None

    @handle_service_errors
    async def approve(
        self,
        *,
        user_id: int,
        operation_id: str,
        db=None,
    ) -> ServiceResult[KnowledgeCommitPreparation | CommitOperationState]:
        """Escribe en Git el snapshot preparado de la operación."""
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            return None, CommitOperationNotFoundError()
        if row.status == COMMIT_COMMITTED:
            if row.documents:
                return row, None
            return self._stored_outcome(row), None
        if row.documents:
            return await self._approve_documents(row, user_id=user_id, db=db)
        if row.status != COMMIT_READY or not row.prepared_content:
            return None, CommitNotPreparedError()

        result, error = await self.commit(
            row.prepared_content,
            user_id=user_id,
            operation_id=operation_id,
            document_type=row.document_type,
            area=row.area,
            db=db,
        )
        if error:
            await self.KnowledgeCommitOperationRepository.update(
                row.id,
                {"status": COMMIT_FAILED, "failure_code": getattr(error, "code", "")},
                db=db,
            )
            return None, error
        assert result is not None
        await self.KnowledgeCommitOperationRepository.update(
            row.id,
            {
                "status": COMMIT_COMMITTED,
                "path": result.path,
                "commit_sha": result.commit,
                "failure_code": "",
            },
            db=db,
        )
        return (
            replace(
                self._stored_outcome(row),
                status=COMMIT_COMMITTED,
                needs="",
                path=result.path,
                commit=result.commit,
                reference=result.reference,
                document_index_status=result.document_index_status,
                commit_artifact_status=result.commit_artifact_status,
            ),
            None,
        )

    async def _approve_documents(
        self,
        row: CommitOperationState,
        *,
        user_id: int,
        db,
    ) -> ServiceResult[CommitOperationState]:
        """Confirma todos los documentos del snapshot en un único commit Git."""
        if row.status != COMMIT_READY or row.clarification is not None:
            return None, CommitNotPreparedError()

        git = self._git_service()
        existing = git.find_commit_for_operation(row.operation_id)
        if existing:
            # Crash entre el commit Git y la persistencia: se recupera el mismo
            # commit solo si incluye cada ruta con exactamente ese contenido.
            if self._matches_existing_commit(git, existing, row.documents):
                outcome, index_error = await self._coordinator(
                    git, db
                ).index_existing(
                    scope=SCOPE_KNOWLEDGE,
                    repo_ref=git.repo_id,
                    workspace_id=None,
                    paths=tuple(
                        document.path for document in row.documents
                    ),
                    commit_sha=existing,
                    context=CommitContext(
                        user_id=user_id,
                        user_label=str(user_id),
                        operation_id=row.operation_id,
                        source="knowledge-commit",
                    ),
                    db=db,
                )
                if index_error:
                    await self._mark_approval_failed(
                        row.id,
                        getattr(index_error, "code", "COMMIT_FAILED"),
                        db,
                    )
                    return None, index_error
                return await self._store_committed_documents(
                    row,
                    commit=existing,
                    outcome=outcome,
                    user_id=user_id,
                    db=db,
                )
            await self._mark_approval_failed(
                row.id, CommitConflictError.code, db
            )
            return None, CommitConflictError()

        collision = next(
            (
                document
                for document in row.documents
                if git.exists(document.path)
            ),
            None,
        )
        if collision is not None:
            await self._mark_approval_failed(
                row.id, CommitConflictError.code, db
            )
            return None, CommitConflictError()

        destinations = self._destinations(git)
        if not destinations:
            await self._mark_approval_failed(
                row.id, AreaUnconfiguredError.code, db
            )
            return None, AreaUnconfiguredError()

        reasons = self._document_validation_reasons(
            row.documents, git, destinations
        )
        if reasons:
            await self._mark_approval_failed(
                row.id, ValidationFailedError.code, db
            )
            return None, ValidationFailedError(
                "The prepared documents are no longer valid: "
                + ", ".join(reasons),
                details={"validation_errors": reasons},
            )

        count = len(row.documents)
        label = "document" if count == 1 else "documents"
        try:
            outcome, error = await self._coordinator(git, db).commit_content(
                scope=SCOPE_KNOWLEDGE,
                repo_ref=git.repo_id,
                workspace_id=None,
                changes=[
                    MarkdownChange(document.path, document.content)
                    for document in row.documents
                ],
                git_message=f"Commit {count} {label} to Knowledge",
                context=CommitContext(
                    user_id=user_id,
                    user_label=str(user_id),
                    operation_id=row.operation_id,
                    source="knowledge-commit",
                ),
                db=db,
            )
        except Exception as exc:  # noqa: BLE001 — nunca dejar READY en silencio
            await self._mark_approval_failed(
                row.id, CommitFailedError.code, db
            )
            return None, CommitFailedError(
                str(exc) or "The commit failed."
            )
        if error:
            await self._mark_approval_failed(
                row.id, getattr(error, "code", "COMMIT_FAILED"), db
            )
            return None, error
        assert outcome is not None
        return await self._store_committed_documents(
            row,
            commit=outcome.commit_sha,
            outcome=outcome,
            user_id=user_id,
            db=db,
        )

    def _document_validation_reasons(
        self,
        documents: Sequence,
        git: GitService,
        destinations: Sequence[AreaChoice],
    ) -> list[str]:
        """Diagnóstico completo antes de escribir cualquier documento."""
        validator = ValidationService(git)
        allowed = {
            (choice.category, choice.area) for choice in destinations
        }
        reasons: list[str] = []
        paths: set[str] = set()
        for document in documents:
            prefix = f"{document.document_id}:"
            reasons.extend(
                f"{prefix}{issue.reason}"
                for issue in validator.validate_okf_detailed(document.content)
            )
            if document.document_type not in PROMOTABLE_TYPES:
                reasons.append(f"{prefix}commit_type_not_promotable")
            if (
                document.document_type == ARTIFACT_TYPE
                and not _is_media_manifest(document.content)
            ):
                reasons.append(f"{prefix}commit_artifact_reserved")
            category = _category_for_type(document.document_type)
            if not category or category not in PROMOTABLE_CATEGORIES:
                reasons.append(f"{prefix}commit_category_not_promotable")
            if document.category != category:
                reasons.append(f"{prefix}commit_category_mismatch")
            if (
                read_frontmatter(document.content).get("type", "")
                != document.document_type
            ):
                reasons.append(f"{prefix}commit_type_mismatch")
            if (category, document.area) not in allowed:
                reasons.append(f"{prefix}commit_area_not_authorized")
            if not self._canonical_document_path(document):
                reasons.append(f"{prefix}commit_path_not_canonical")
            if document.path in paths:
                reasons.append(f"{prefix}commit_path_duplicated")
            paths.add(document.path)
        return reasons

    @staticmethod
    def _canonical_document_path(document) -> bool:
        """La ruta persistida debe corresponder a su categoría, área y título."""
        if not document.path or not document.path.endswith(".md"):
            return False
        base = (
            f"{document.category}/{document.area}/"
            f"{slugify_title(document.title)}"
        )
        if not document.path.startswith(base):
            return False
        return bool(re.fullmatch(r"(?:-\d+)?\.md", document.path[len(base):]))

    @staticmethod
    def _matches_existing_commit(
        git: GitService, commit: str, documents: Sequence
    ) -> bool:
        if not documents:
            return False
        committed_paths = set(git.commit_bundle(commit).paths)
        return all(
            document.path
            and document.path in committed_paths
            and git.exists(document.path)
            and git.read(document.path) == document.content
            for document in documents
        )

    async def _mark_approval_failed(
        self, row_id: int, failure_code: str, db
    ) -> None:
        """Deja constancia del fallo sin tocar el snapshot preparado."""
        await self.KnowledgeCommitOperationRepository.update(
            row_id,
            {
                "failure_code": failure_code,
                "stage": COMMIT_STAGE_FAILED,
                "journal": CommitJournal(
                    action="approve",
                    stage=COMMIT_STAGE_FAILED,
                    failure_code=failure_code,
                    at=datetime.now(timezone.utc).isoformat(),
                ),
            },
            db=db,
        )

    async def _store_committed_documents(
        self,
        row: CommitOperationState,
        *,
        commit: str,
        outcome,
        user_id: int,
        db,
    ) -> ServiceResult[CommitOperationState]:
        """Persiste el mismo commit para todos los documentos del snapshot."""
        documents = tuple(
            document.model_copy(
                update={
                    "status": COMMIT_COMMITTED,
                    "commit": commit,
                    "reference": stable_reference(
                        document.path,
                        hashlib.sha256(
                            document.content.encode("utf-8")
                        ).hexdigest(),
                    ),
                }
            )
            for document in row.documents
        )
        decision = CommitDecision(
            action=COMMIT_ACTION_APPROVE,
            status=COMMIT_COMMITTED,
            at=datetime.now(timezone.utc).isoformat(),
            user_id=user_id,
            commit=commit,
            document_index_status=(
                outcome.document_index_status if outcome else ""
            ),
            commit_artifact_status=(
                outcome.commit_artifact_status if outcome else ""
            ),
        )
        journal = CommitJournal(
            action="approve",
            stage=COMMIT_STAGE_INDEXED,
            commit=commit,
            document_index_status=decision.document_index_status,
            commit_artifact_status=decision.commit_artifact_status,
            at=decision.at,
        )
        primary = documents[0] if documents else None
        updated = await self.KnowledgeCommitOperationRepository.update(
            row.id,
            {
                "status": COMMIT_COMMITTED,
                "needs": "",
                "path": primary.path if primary else "",
                "document_type": primary.document_type if primary else "",
                "category": primary.category if primary else "",
                "area": primary.area if primary else "",
                "commit_sha": commit,
                "failure_code": "",
                "stage": COMMIT_STAGE_INDEXED,
                "documents": documents,
                "clarification": None,
                "decision": decision,
                "journal": journal,
            },
            db=db,
        )
        if updated is None:
            return None, CommitOperationNotFoundError()
        return updated, None

    @handle_service_errors
    async def reject(
        self,
        *,
        user_id: int,
        operation_id: str,
        db=None,
    ) -> ServiceResult[KnowledgeCommitPreparation | CommitOperationState]:
        """Descarta la escritura y conserva la traza mínima."""
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            return None, CommitOperationNotFoundError()
        if row.status == COMMIT_COMMITTED:
            return None, CommitAlreadyCommittedError()
        if row.documents:
            # Un rechazo multi-documento no puede dejar cuerpos preparados.
            return await self.decline(
                user_id=user_id, operation_id=operation_id, db=db
            )
        if row.status != COMMIT_REJECTED:
            await self.KnowledgeCommitOperationRepository.update(
                row.id, {"status": COMMIT_REJECTED, "needs": ""}, db=db
            )
        return (
            replace(
                self._stored_outcome(row),
                status=COMMIT_REJECTED,
                needs="",
                message="The commit was rejected.",
            ),
            None,
        )

    @handle_service_errors
    async def decline(
        self,
        *,
        user_id: int,
        operation_id: str,
        db=None,
    ) -> ServiceResult[CommitOperationState]:
        """Termina la operación y borra el contenido pendiente.

        La declinación es terminal: solo sobreviven el User, el identificador,
        el estado y la decisión. Los cuerpos preparados no se conservan, de
        modo que la aprobación posterior no puede escribirlos.
        """
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            return None, CommitOperationNotFoundError()
        if row.status == COMMIT_COMMITTED:
            return None, CommitAlreadyCommittedError()
        if row.status == COMMIT_REJECTED:
            return row, None

        decision = CommitDecision(
            action=COMMIT_ACTION_DECLINE,
            status=COMMIT_REJECTED,
            at=datetime.now(timezone.utc).isoformat(),
            user_id=user_id,
        )
        declined = await self.KnowledgeCommitOperationRepository.update(
            row.id,
            {
                "status": COMMIT_REJECTED,
                "needs": "",
                "content": "",
                "prepared_content": "",
                "document_type": "",
                "category": "",
                "area": "",
                "type_confidence": 0.0,
                "area_confidence": 0.0,
                "normalized": False,
                "model": "",
                "path": "",
                "commit_sha": "",
                "failure_code": "",
                "documents": (),
                "clarification": None,
                "decision": decision,
            },
            db=db,
            user_id=user_id,
        )
        if declined is None:
            return None, CommitOperationNotFoundError()
        return declined, None

    @handle_service_errors
    async def commit(
        self,
        content: str,
        user_id: int,
        operation_id: str = "",
        document_type: str = "",
        area: str = "",
        db=None,
    ) -> ServiceResult[KnowledgeCommitResult]:
        """Valida el destino preparado y crea un commit por operación."""
        if not content.strip():
            return None, ValidationFailedError("The document is empty.")

        git = self._git_service()
        validator = ValidationService(git)
        reasons = validator.validate_okf(content)
        if reasons:
            return None, ValidationFailedError(
                "The document does not satisfy OKF: " + ", ".join(reasons)
            )

        if not document_type or not area:
            return None, ValidationFailedError("The commit destination is required.")
        if document_type not in PROMOTABLE_TYPES:
            return None, CategoryNotPromotableError()
        if document_type == ARTIFACT_TYPE and not _is_media_manifest(content):
            return None, ValidationFailedError(
                "The artifact type is reserved for manifests of non-text resources."
            )

        fields = read_frontmatter(content)
        if fields.get("type", "") != document_type:
            return None, ValidationFailedError(
                "The document type does not match the destination type."
            )
        category = _category_for_type(document_type)
        if not category or category not in PROMOTABLE_CATEGORIES:
            return None, CategoryNotPromotableError()

        index_path = f"{category}/{area}/index.md"
        if not git.exists(index_path):
            return None, AreaNotFoundError()
        if read_frontmatter(git.read(index_path)).get("type") != document_type:
            return None, AreaNotFoundError()

        trace(
            "commit.destination",
            document_type=document_type,
            category=category,
            area=area,
        )
        title = fields.get("title", "")
        path = f"{category}/{area}/{slugify_title(title)}.md"
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        existing = git.find_commit_for_operation(operation_id)
        if existing:
            if git.exists(path) and git.read(path) == content:
                trace("commit.committed", path=path, commit=existing, reused=True)
                return KnowledgeCommitResult(
                    path=path,
                    commit=existing,
                    reference=stable_reference(path, content_hash),
                    category=category,
                    area=area,
                ), None
            trace("commit.conflict", path=path, commit=existing)
            return None, CommitConflictError()

        path = self._unique_path(git, path)
        outcome, error = await self._coordinator(git, db).commit_content(
            scope=SCOPE_KNOWLEDGE,
            repo_ref=git.repo_id,
            workspace_id=None,
            changes=[MarkdownChange(path, content)],
            git_message=f"Commit {document_type} to {category}/{area}",
            context=CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                operation_id=operation_id,
                source="knowledge-commit",
            ),
            db=db,
        )
        if error:
            trace("commit.failed", code=getattr(error, "code", ""))
            return None, error
        assert outcome is not None
        trace(
            "commit.committed",
            path=path,
            commit=outcome.commit_sha,
            document_index_status=outcome.document_index_status,
            commit_artifact_status=outcome.commit_artifact_status,
        )
        return KnowledgeCommitResult(
            path=path,
            commit=outcome.commit_sha,
            reference=stable_reference(path, content_hash),
            category=category,
            area=area,
            document_index_status=outcome.document_index_status,
            commit_artifact_status=outcome.commit_artifact_status,
            artifacts=outcome.artifacts,
        ), None
