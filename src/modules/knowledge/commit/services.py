"""Commit explícito de contenido a Knowledge.

El chat no elige ruta ni área. Envía contenido OKF y el backend resuelve
la categoría por el ``type`` del frontmatter y el área comparando el
contenido con las descripciones de los ``index.md``. Si no hay un área
claramente ganadora, no se escribe nada y se devuelven los candidatos.
"""

import hashlib
import re

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...documents.areas import slugify_title
from ...documents.constants import CATEGORY_TYPES, PROMOTABLE_CATEGORIES
from ...documents.git.locator import RepositoryLocator
from ...documents.git.schemas import CommitContext
from ...documents.git.services import GitService
from ...documents.proposal.validation import ValidationService
from ...documents.search.services import read_frontmatter, stable_reference
from ..exceptions import ValidationFailedError
from .exceptions import (
    AreaAmbiguousError,
    AreaNotFoundError,
    CategoryNotPromotableError,
    CommitConflictError,
)
from .schemas import AreaCandidate, KnowledgeCommitResult

#: Afinidad mínima para aceptar un área sin preguntar.
AREA_MIN_SCORE = 0.2

#: Diferencia mínima entre la mejor área y la siguiente.
AREA_MIN_MARGIN = 0.05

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


class KnowledgeCommitService(Service):
    """Resuelve el destino y confirma un documento en Knowledge."""

    def __init__(
        self,
        git: GitService | None = None,
        locator: RepositoryLocator | None = None,
    ) -> None:
        super().__init__()
        self._git = git
        self._locator = locator or RepositoryLocator()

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
    async def commit(
        self,
        content: str,
        user_id: int,
        operation_id: str = "",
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
        git.write_atomic(path, content)
        commit = git.commit(
            [path],
            f"Commit {document_type} to {category}/{area.area}",
            CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                operation_id=operation_id,
                source="knowledge-commit",
            ),
        )
        return KnowledgeCommitResult(
            path=path,
            commit=commit.commit,
            reference=stable_reference(path, content_hash),
            category=category,
            area=area.area,
        ), None
