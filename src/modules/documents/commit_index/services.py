"""Indexación de los artefactos derivados de un commit.

Cada commit produce exactamente dos registros: el memo (mensaje ``-m`` sin
trailers) y un único diff consolidado con todos los parches. Ambos son
manifiestos Markdown virtuales que se guardan en su propia tabla: nunca se
escriben en el repositorio Git ni se validan como documentos canónicos.
"""

import hashlib
import json
from typing import Protocol

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from ...ai.configuration import AIConfigurationService
from ...ai.embedding.services import configured_embedding_provider
from ...ai.providers.contracts import EmbeddingInput, Vector
from ..constants import INDEX_READY, KNOWLEDGE_CATEGORIES
from ..git.schemas import CommitBundle, CommitContext
from .constants import COMMIT_INDEX_STALE, COMMIT_KIND_DIFF, COMMIT_KIND_MEMO, REASON_EMPTY_DIFF
from .repository import CommitIndexRepository
from .schemas import CommitIndexRecordRead


@dataclass(frozen=True)
class CommitIndexOutcome:
    """Estado del índice memo/diff de un commit."""

    status: str
    artifacts: tuple[CommitIndexRecordRead, ...] = field(default_factory=tuple)
    reason_codes: tuple[str, ...] = field(default_factory=tuple)


class VectorizingProvider(Protocol):
    """Provider de embeddings que además valida y declara su identidad."""

    model_id: str
    model_version: str
    dimensions: int

    def chunk(self, text: str, content_hash: str) -> list[tuple[str, str]]: ...

    async def embed(self, input: EmbeddingInput) -> list[Vector]: ...

    def validate(self, vectors: list[Vector], expected: int) -> None: ...


class CommitIndexService:
    """Construye y vectoriza los manifiestos memo y diff de un commit."""

    def __init__(
        self,
        provider=None,
        repository: CommitIndexRepository | None = None,
        configuration_service=None,
    ):
        self._provider = provider
        self._records = repository or CommitIndexRepository()
        self._configuration = configuration_service or AIConfigurationService()

    def _prepare_identity(self) -> tuple["VectorizingProvider", tuple[str, ...]]:
        if self._provider is not None:
            return self._provider, ()
        return configured_embedding_provider(), ()

    async def index_commit(
        self,
        bundle: CommitBundle,
        scope: str,
        repo_ref: str,
        workspace_id: int | None = None,
        context: CommitContext | None = None,
        db: AsyncSession | None = None,
    ) -> CommitIndexOutcome:
        """Indexa memo y diff del commit, sin revertirlo si algo falla."""
        categories, areas = self._taxonomy(bundle.paths)
        provider, _ = self._prepare_identity()
        artifacts: list[CommitIndexRecordRead] = []
        reasons: list[str] = []

        for kind, content in self._manifests(
            bundle, scope, repo_ref, workspace_id, context, categories, areas
        ):
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            record = await self._records.upsert_record(
                repo_ref=repo_ref,
                commit_sha=bundle.commit,
                scope=scope,
                kind=kind,
                content_md=content,
                content_hash=content_hash,
                operation_id=context.operation_id if context else "",
                workspace_id=workspace_id,
                categories=categories,
                areas=areas,
                paths=list(bundle.paths),
                author_user_id=context.user_id if context else 0,
                actor_profile_id=context.actor_profile_id if context else None,
                index_status=COMMIT_INDEX_STALE,
                db=db,
            )

            if kind == COMMIT_KIND_DIFF and not bundle.diff.strip():
                reasons.append(REASON_EMPTY_DIFF)
                artifacts.append(record)
                continue

            try:
                chunks = provider.chunk(content, content_hash)
                texts = [text for _chunk_id, text in chunks]
                vectors = await provider.embed(
                    EmbeddingInput(
                        texts=tuple(texts),
                        content_hash=content_hash,
                        model_version=provider.model_version,
                    )
                )
                provider.validate(vectors, len(texts))
                await self._records.replace_embeddings(
                    record.id,
                    content_hash=content_hash,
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
                    dimensions=getattr(provider, "dimensions", 0) or len(vectors[0].values),
                    db=db,
                )
                await self._records.update_status(record.id, INDEX_READY, db=db)
                artifacts.append(record.model_copy(update={"index_status": INDEX_READY}))
            except Exception:  # noqa: BLE001 — un fallo de índice no revierte Git
                reasons.append("INDEX_FAILED")
                artifacts.append(record)

        status = (
            INDEX_READY
            if artifacts and all(row.index_status == INDEX_READY for row in artifacts)
            else COMMIT_INDEX_STALE
        )
        return CommitIndexOutcome(
            status=status,
            artifacts=tuple(artifacts),
            reason_codes=tuple(sorted(set(reasons))),
        )

    def _manifests(
        self,
        bundle: CommitBundle,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        context: CommitContext | None,
        categories: list[str],
        areas: list[str],
    ) -> list[tuple[str, str]]:
        metadata = self._metadata(
            bundle, scope, repo_ref, workspace_id, context, categories, areas
        )
        memo = "\n".join(
            [metadata(kind=COMMIT_KIND_MEMO), "", bundle.memo or ""]
        )
        diff_body = self._diff_sections(bundle.diff)
        diff = "\n".join(
            [
                metadata(kind=COMMIT_KIND_DIFF),
                "",
                f"# Commit diff {bundle.commit}",
                "",
                diff_body,
            ]
        )
        return [(COMMIT_KIND_MEMO, memo), (COMMIT_KIND_DIFF, diff)]

    def _metadata(
        self,
        bundle: CommitBundle,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        context: CommitContext | None,
        categories: list[str],
        areas: list[str],
    ):
        def build(kind: str) -> str:
            lines = [
                "---",
                f"kind: {kind}",
                f"resource: commit:{scope}:{repo_ref}:{bundle.commit}:{kind}",
                f'commit_sha: "{bundle.commit}"',
                f'scope: "{scope}"',
                f'repo_ref: "{repo_ref}"',
                f"workspace_id: {workspace_id if workspace_id is not None else 'null'}",
                f"operation_id: {context.operation_id if context else ''}",
                f"categories: {json.dumps(categories, ensure_ascii=False)}",
                f"areas: {json.dumps(areas, ensure_ascii=False)}",
                f"paths: {json.dumps(list(bundle.paths), ensure_ascii=False)}",
                "---",
            ]
            return "\n".join(lines)

        return build

    def _taxonomy(self, paths: tuple[str, ...]) -> tuple[list[str], list[str]]:
        categories: set[str] = set()
        areas: set[str] = set()
        for path in paths:
            parts = [part for part in path.replace("\\", "/").split("/") if part]
            if len(parts) < 2 or parts[0] not in KNOWLEDGE_CATEGORIES:
                continue
            categories.add(parts[0])
            areas.add(parts[1])
        return sorted(categories), sorted(areas)

    def _diff_sections(self, diff: str) -> str:
        """Convierte el diff consolidado en secciones por archivo."""
        import re

        if not diff.strip():
            return "## Diff\n\n```diff\n```\n"

        blocks = re.split(r"(?m)^(?=diff --git )", diff)
        sections: list[str] = []
        for block in blocks:
            if not block.strip():
                continue
            first_line, _, _ = block.partition("\n")
            match = re.match(r"diff --git a/(.*?) b/(.*)", first_line)
            path = match.group(2) if match else ""
            heading = f"## {path}" if path else "## Diff"
            sections.append(f"{heading}\n```diff\n{block.strip()}\n```")
        return "\n\n".join(sections)
