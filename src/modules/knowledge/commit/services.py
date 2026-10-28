"""Commit explícito de contenido a Knowledge.

El chat no elige ruta ni área. Envía contenido OKF y el backend resuelve
la categoría por el ``type`` del frontmatter y el área comparando el
contenido con las descripciones de los ``index.md``. Si no hay un área
claramente ganadora, no se escribe nada y se devuelven los candidatos.
"""

import hashlib
import re

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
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
from ...ai.normalizer.services import CommitNormalizerService
from ..document.services import KnowledgeDocumentService
from ..embedding.services import KnowledgeEmbeddingService
from ..exceptions import ValidationFailedError
from .exceptions import (
    AreaAmbiguousError,
    AreaNotFoundError,
    CategoryNotPromotableError,
    CommitConflictError,
)
from .schemas import (
    AreaCandidate,
    KnowledgeCommitPreparation,
    KnowledgeCommitResult,
)

#: Afinidad mínima para aceptar un área sin preguntar.
AREA_MIN_SCORE = 0.2

#: Diferencia mínima entre la mejor área y la siguiente.
AREA_MIN_MARGIN = 0.05

#: Llamadas al modelo en total, incluida la normalización inicial.
MAX_NORMALIZATION_ATTEMPTS = 3

#: Proporción mínima del contenido que una corrección debe conservar.
#: Una reparación de formato solo añade delimitadores y metadatos, así que
#: perder texto significa que el modelo reescribió o truncó el documento.
PRESERVATION_RATIO = 0.8

#: Tipos que pueden terminar en una categoría promocionable de Knowledge.
PROMOTABLE_TYPES = tuple(
    CATEGORY_TYPES[category] for category in PROMOTABLE_CATEGORIES
)


def _content_weight(text: str) -> int:
    """Caracteres con contenido: ignora espacios, saltos y marcas de formato."""
    return len("".join(text.split()))

#: Palabras que no aportan a la comparación de alcance.
_STOPWORDS = {
    "para",
    "porque",
    "como",
    "cuando",
    "desde",
    "entre",
    "sobre",
    "todos",
    "todas",
    "este",
    "esta",
    "estos",
    "estas",
    "with",
    "from",
    "that",
    "this",
    "these",
    "those",
    "into",
    "document",
    "contenido",
}

_WORD_PATTERN = re.compile(r"[a-z0-9áéíóúñü]+")
_FRONTMATTER_PATTERN = re.compile(r"^---\s*\n.*?\n---\s*\n", re.DOTALL)


def _tokens(text: str) -> set[str]:
    body = _FRONTMATTER_PATTERN.sub("", text)
    return {
        token
        for token in _WORD_PATTERN.findall(body.lower())
        if len(token) >= 4 and token not in _STOPWORDS
    }


def _category_for_type(document_type: str) -> str:
    for category, candidate_type in CATEGORY_TYPES.items():
        if candidate_type == document_type:
            return category
    return ""


@Services(KnowledgeDocumentService, KnowledgeEmbeddingService, CommitNormalizerService)
class KnowledgeCommitService(Service):
    """Resuelve el destino y confirma un documento en Knowledge."""

    KnowledgeDocumentService: KnowledgeDocumentService
    KnowledgeEmbeddingService: KnowledgeEmbeddingService
    CommitNormalizerService: CommitNormalizerService

    def __init__(
        self,
        git: GitService | None = None,
        locator: RepositoryLocator | None = None,
    ) -> None:
        super().__init__()
        self._git = git
        self._locator = locator or RepositoryLocator()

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
        if documents is None or embeddings is None:
            from core.lib.register.container import resolve

            documents = documents or resolve(KnowledgeDocumentService)
            embeddings = embeddings or resolve(KnowledgeEmbeddingService)
        return CommitCoordinator(
            git=git,
            markdown_indexer=KnowledgeMarkdownIndexer(
                IndexService(git), documents, embeddings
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

    def _areas(
        self,
        git: GitService,
        category: str,
        document_type: str,
        content: str,
    ) -> list[AreaCandidate]:
        content_tokens = _tokens(content)
        candidates: list[AreaCandidate] = []
        for path in git.list_documents(category):
            parts = path.split("/")
            if len(parts) != 3 or parts[2] != "index.md":
                continue
            index_content = git.read(path)
            fields = read_frontmatter(index_content)
            if fields.get("type") != document_type:
                continue
            index_tokens = _tokens(index_content)
            overlap = len(content_tokens & index_tokens)
            score = overlap / max(1, len(content_tokens))
            candidates.append(
                AreaCandidate(
                    category=category,
                    area=parts[1],
                    path=path,
                    score=score,
                )
            )
        candidates.sort(key=lambda candidate: (-candidate.score, candidate.area))
        return candidates

    def _resolve_area(
        self,
        git: GitService,
        category: str,
        document_type: str,
        content: str,
    ) -> tuple[AreaCandidate | None, list[AreaCandidate]]:
        candidates = self._areas(git, category, document_type, content)
        if not candidates or candidates[0].score < AREA_MIN_SCORE:
            return None, candidates
        if (
            len(candidates) > 1
            and candidates[0].score - candidates[1].score < AREA_MIN_MARGIN
        ):
            return None, candidates
        return candidates[0], candidates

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

    @handle_service_errors
    async def prepare(
        self,
        content: str,
        db=None,
    ) -> ServiceResult[KnowledgeCommitPreparation]:
        """Normaliza el documento y comprueba su destino antes de escribir.

        El modelo configurado reescribe solo la estructura. Si su salida no
        cumple OKF, se le devuelve el documento anterior con los motivos
        estructurados, hasta ``MAX_NORMALIZATION_ATTEMPTS`` llamadas en
        total. La categoría y el área se resuelven aquí con las mismas
        reglas que el commit; si no hay un área clara, se devuelven los
        candidatos y no se escribe nada.
        """
        if not content.strip():
            return None, ValidationFailedError("The document is empty.")

        normalization, error = await self.CommitNormalizerService.normalize(
            content, allowed_types=PROMOTABLE_TYPES, db=db
        )
        if error:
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
            return None, ValidationFailedError(
                "The document does not satisfy OKF: "
                + ", ".join(issue.reason for issue in issues),
                details={
                    "attempts": attempts,
                    "validation_errors": [issue.as_dict() for issue in issues],
                },
            )

        document = normalization.content
        fields = read_frontmatter(document)
        document_type = fields.get("type", "")
        category = _category_for_type(document_type)
        if not category or category not in PROMOTABLE_CATEGORIES:
            return None, CategoryNotPromotableError()

        area, candidates = self._resolve_area(
            git, category, document_type, document
        )
        if area is None:
            ambiguous = bool(candidates) and candidates[0].score >= AREA_MIN_SCORE
            return (
                KnowledgeCommitPreparation(
                    content=document,
                    normalized=normalization.applied,
                    model=normalization.model,
                    status="ambiguous" if ambiguous else "unknown_area",
                    category=category,
                    area="",
                    candidates=tuple(candidates),
                    message=(
                        "More than one Knowledge area matches the document."
                        if ambiguous
                        else "No Knowledge area matches the document."
                    ),
                ),
                None,
            )

        return (
            KnowledgeCommitPreparation(
                content=document,
                normalized=normalization.applied,
                model=normalization.model,
                status="ready",
                category=category,
                area=area.area,
                candidates=tuple(candidates),
            ),
            None,
        )

    @handle_service_errors
    async def list_commit_types(self) -> ServiceResult[tuple[str, ...]]:
        """Tipos OKF que el commit explícito acepta en Knowledge."""
        return PROMOTABLE_TYPES, None

    @handle_service_errors
    async def commit(
        self,
        content: str,
        user_id: int,
        operation_id: str = "",
        db=None,
    ) -> ServiceResult[KnowledgeCommitResult]:
        """Resuelve el destino, valida y crea un commit por operación."""
        if not content.strip():
            return None, ValidationFailedError("The document is empty.")

        git = self._git_service()
        validator = ValidationService(git)
        reasons = validator.validate_okf(content)
        if reasons:
            return None, ValidationFailedError(
                "The document does not satisfy OKF: " + ", ".join(reasons)
            )

        fields = read_frontmatter(content)
        document_type = fields.get("type", "")
        category = _category_for_type(document_type)
        if not category or category not in PROMOTABLE_CATEGORIES:
            return None, CategoryNotPromotableError()

        area, candidates = self._resolve_area(
            git, category, document_type, content
        )
        if area is None:
            if candidates and candidates[0].score >= AREA_MIN_SCORE:
                return None, AreaAmbiguousError()
            return None, AreaNotFoundError()

        title = fields.get("title", "")
        path = f"{category}/{area.area}/{slugify_title(title)}.md"
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        existing = git.find_commit_for_operation(operation_id)
        if existing:
            if git.exists(path) and git.read(path) == content:
                return KnowledgeCommitResult(
                    path=path,
                    commit=existing,
                    reference=stable_reference(path, content_hash),
                    category=category,
                    area=area.area,
                ), None
            return None, CommitConflictError()

        path = self._unique_path(git, path)
        outcome, error = await self._coordinator(git, db).commit_content(
            scope=SCOPE_KNOWLEDGE,
            repo_ref=git.repo_id,
            workspace_id=None,
            changes=[MarkdownChange(path, content)],
            git_message=f"Commit {document_type} to {category}/{area.area}",
            context=CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                operation_id=operation_id,
                source="knowledge-commit",
            ),
            db=db,
        )
        if error:
            return None, error
        return KnowledgeCommitResult(
            path=path,
            commit=outcome.commit_sha,
            reference=stable_reference(path, content_hash),
            category=category,
            area=area.area,
            document_index_status=outcome.document_index_status,
            commit_artifact_status=outcome.commit_artifact_status,
            artifacts=outcome.artifacts,
        ), None
