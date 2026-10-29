"""Commit explícito de contenido a Knowledge.

El chat no elige ruta ni área. El flujo de commit normaliza el documento,
clasifica el tipo promocionable y el área entre las existentes, y guarda ese
snapshot como una operación con estado. Nada se escribe en Git hasta que la
persona aprueba: la aprobación escribe exactamente el documento preparado y el
rechazo lo conserva en la traza.
"""

import hashlib
import re
from dataclasses import replace

from core.config.settings import settings
from core.lib.debug import trace
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...documents.areas import slugify_title
from ...documents.commit_index.coordinator import CommitCoordinator, MarkdownChange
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
from .constants import (
    ARTIFACT_TYPE,
    COMMIT_COMMITTED,
    COMMIT_FAILED,
    COMMIT_NEEDS_CLARIFICATION,
    COMMIT_READY,
    COMMIT_REJECTED,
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
)
from .repository import KnowledgeCommitOperationRepository
from .schemas import (
    AreaChoice,
    CommitOperationState,
    KnowledgeCommitPreparation,
    KnowledgeCommitResult,
)

#: Llamadas al modelo en total, incluida la normalización inicial.
MAX_NORMALIZATION_ATTEMPTS = 3

#: Proporción mínima del contenido que una corrección debe conservar.
#: Una reparación de formato solo añade delimitadores y metadatos, así que
#: perder texto significa que el modelo reescribió o truncó el documento.
PRESERVATION_RATIO = 0.8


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
    ) -> None:
        super().__init__()
        self._git = git
        self._locator = locator or RepositoryLocator()
        self._classifier = classifier or KnowledgeCommitClassifier()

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

        if issues:
            trace(
                "commit.prepare.normalized",
                applied=normalization.applied,
                model=normalization.model,
                attempts=attempts,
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
        else:
            if not choices:
                trace("commit.prepare.area", source="classifier", unconfigured=True)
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

        trace(
            "commit.prepare.ready",
            category=category,
            area=chosen_area,
            document_type=chosen_type,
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
    async def list_commit_types(self) -> ServiceResult[tuple[str, ...]]:
        """Tipos OKF que el commit explícito acepta en Knowledge."""
        return PROMOTABLE_TYPES, None

    # --- Operación de commit con estado --------------------------------------

    async def _operation(self, user_id: int, operation_id: str, db):
        return await self.KnowledgeCommitOperationRepository.get_by_operation_id(
            user_id, operation_id, db=db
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
        elif row.content != content:
            return None, CommitConflictError()
        elif row.status in (COMMIT_COMMITTED, COMMIT_REJECTED, COMMIT_READY):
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
        return await self._store(row, preparation, db), None

    @handle_service_errors
    async def approve(
        self,
        *,
        user_id: int,
        operation_id: str,
        db=None,
    ) -> ServiceResult[KnowledgeCommitPreparation]:
        """Escribe en Git el documento preparado de la operación."""
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            return None, CommitOperationNotFoundError()
        if row.status == COMMIT_COMMITTED:
            return self._stored_outcome(row), None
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

    @handle_service_errors
    async def reject(
        self,
        *,
        user_id: int,
        operation_id: str,
        db=None,
    ) -> ServiceResult[KnowledgeCommitPreparation]:
        """Descarta la escritura y conserva el documento preparado en la traza."""
        row = await self._operation(user_id, operation_id, db)
        if row is None:
            return None, CommitOperationNotFoundError()
        if row.status == COMMIT_COMMITTED:
            return None, CommitAlreadyCommittedError()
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
