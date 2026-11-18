"""Búsqueda por similitud sobre los artefactos de commit.

Nunca cruza scopes ni workspaces: el filtro de scope, repositorio y
workspace se aplica en la consulta, no después de recuperar.
"""

import json
from typing import Sequence

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.repository import Repository

from ...ai.embedding.services import cosine_similarity
from ..search.schemas import SearchHit
from ..search.services import body_of
from .constants import COMMIT_KIND_DIFF, COMMIT_KIND_MEMO
from .repository import CommitIndexRepository


def _source_kind(kind: str) -> str:
    if kind == COMMIT_KIND_MEMO:
        return "commit_memo"
    if kind == COMMIT_KIND_DIFF:
        return "commit_diff"
    return "document"


@Repositories(CommitIndexRepository)
class CommitIndexSearchRepository(Repository):
    """Recupera fragmentos memo/diff del scope autorizado."""

    CommitIndexRepository: CommitIndexRepository

    @injectable
    async def search_similar(
        self,
        query_vector: Sequence[float],
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        model_id: str,
        model_version: str,
        dimensions: int,
        area: str | None = None,
        category: str | None = None,
        limit: int = 10,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[SearchHit]:
        embeddings = await self.CommitIndexRepository.list_ready_embeddings(
            scope=scope,
            workspace_id=workspace_id,
            model_id=model_id,
            model_version=model_version,
            dimensions=dimensions,
            db=db,
        )
        best: dict[str, SearchHit] = {}
        for embedding in embeddings:
            if embedding.repo_ref != repo_ref:
                continue
            if category and category not in self._categories_from_content(embedding.content_md):
                continue
            if area and area not in self._areas_from_content(embedding.content_md):
                continue
            score = cosine_similarity(tuple(query_vector), tuple(embedding.vector))
            reference = (
                f"commit:{scope}:{repo_ref}:{embedding.commit_sha}:{embedding.kind}"
            )
            hit = SearchHit(
                reference=reference,
                path=reference,
                commit=embedding.commit_sha,
                excerpt=body_of(embedding.content_md)[:240],
                score=score,
                document_id=reference,
                chunk_id=embedding.chunk_id,
                source_kind=_source_kind(embedding.kind),
                scope=scope,
                workspace_id=workspace_id,
                repo_ref=repo_ref,
                commit_sha=embedding.commit_sha,
                index_status=embedding.status,
            )
            current = best.get(reference)
            if current is None or hit.score > current.score:
                best[reference] = hit
        hits = sorted(best.values(), key=lambda hit: (-hit.score, hit.path))
        return hits[:limit]

    def _areas_from_content(self, content: str) -> list[str]:
        for line in content.splitlines():
            if not line.startswith("areas:"):
                continue
            try:
                values = json.loads(line.partition(":")[2].strip())
            except ValueError:
                return []
            return [str(value) for value in values] if isinstance(values, list) else []
        return []

    def _categories_from_content(self, content: str) -> list[str]:
        for line in content.splitlines():
            if not line.startswith("categories:"):
                continue
            try:
                values = json.loads(line.partition(":")[2].strip())
            except ValueError:
                return []
            return [str(value) for value in values] if isinstance(values, list) else []
        return []
