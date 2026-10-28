"""Reindexación explícita de los artefactos de un commit.

La reindexación reconstituye memo y diff desde ``CommitIndexRecord.content_md``
—no vuelve a leer Git para el memo— y es idempotente: si el contenido y la
identidad del modelo no cambiaron, no se reescriben vectores.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.register.service import Service

from ...ai.embedding.services import configured_embedding_provider
from ...ai.providers.contracts import EmbeddingInput
from ..constants import INDEX_READY
from ..errors import ValidationFailedError
from .constants import COMMIT_INDEX_STALE, COMMIT_KIND_DIFF
from .repository import CommitIndexRepository


class CommitIndexReindexService(Service):
    """Reindexa los registros memo/diff de un commit ya confirmado."""

    def __init__(self, provider=None, repository: CommitIndexRepository | None = None):
        super().__init__()
        self._provider = provider
        self._records = repository or CommitIndexRepository()

    @injectable
    @handle_service_errors
    async def reindex_commit(
        self,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        commit_sha: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[dict]:
        rows = await self._records.list_by_commit(repo_ref, commit_sha, db=db)
        if not rows:
            return None, ValidationFailedError(
                "The commit has no index records for this repository."
            )

        provider = self._provider or configured_embedding_provider()
        artifacts: list[dict] = []
        for row in rows:
            existing = await self._records.list_embeddings(row.id, db=db)
            identity_matches = bool(existing) and all(
                embedding.content_hash == row.content_hash
                and embedding.model_id == provider.model_id
                and embedding.model_version == provider.model_version
                and embedding.dimensions == getattr(provider, "dimensions", 0)
                and embedding.status == INDEX_READY
                for embedding in existing
            )
            if identity_matches:
                await self._records.update_status(row.id, INDEX_READY, db=db)
                artifacts.append({"kind": row.kind, "index_status": INDEX_READY})
                continue

            if row.kind == COMMIT_KIND_DIFF and "```diff\n```" in row.content_md:
                await self._records.update_status(row.id, COMMIT_INDEX_STALE, db=db)
                artifacts.append({"kind": row.kind, "index_status": COMMIT_INDEX_STALE})
                continue

            try:
                chunks = provider.chunk(row.content_md, row.content_hash)
                texts = [text for _chunk_id, text in chunks]
                vectors = await provider.embed(
                    EmbeddingInput(
                        texts=tuple(texts),
                        content_hash=row.content_hash,
                        model_version=provider.model_version,
                    )
                )
                provider.validate(vectors, len(texts))
                await self._records.replace_embeddings(
                    row.id,
                    content_hash=row.content_hash,
                    chunks=[
                        {
                            "chunk_id": vector.chunk_id,
                            "chunk_text_hash": vector.chunk_text_hash,
                            "vector": list(vector.values),
                        }
                        for vector in vectors
                    ],
                    model_id=provider.model_id,
                    model_version=provider.model_version,
                    dimensions=getattr(provider, "dimensions", 0)
                    or len(vectors[0].values),
                    db=db,
                )
                await self._records.update_status(row.id, INDEX_READY, db=db)
                artifacts.append({"kind": row.kind, "index_status": INDEX_READY})
            except Exception:  # noqa: BLE001 — el commit ya existe
                await self._records.update_status(row.id, COMMIT_INDEX_STALE, db=db)
                artifacts.append({"kind": row.kind, "index_status": COMMIT_INDEX_STALE})

        status = (
            INDEX_READY
            if all(item["index_status"] == INDEX_READY for item in artifacts)
            else COMMIT_INDEX_STALE
        )
        return {
            "scope": scope,
            "repo_ref": repo_ref,
            "workspace_id": workspace_id,
            "commit_sha": commit_sha,
            "commit_artifact_status": status,
            "artifacts": artifacts,
        }, None
