"""Coordinación de un commit de contenido y sus dos índices.

El orden es obligatorio y observable:

1. actualizar los Markdown en el repositorio;
2. preparar su reindexación, sin publicarla;
3. confirmar el commit Git;
4. persistir y activar el índice Markdown;
5. indexar memo y diff del commit.

Un fallo de embeddings deja el documento ``stale`` y no revierte Git. Un
fallo de Git descarta la preparación y restaura los documentos cambiados.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol, Sequence

from core.lib.decorators.exceptions import ServiceResult

from ..constants import INDEX_READY, INDEX_STALE
from ..errors import CommitFailedError, RevisionConflictError
from ..git.schemas import CommitBundle, CommitContext
from ..git.services import GitService
from ..index.prepared import MarkdownSource, PreparedDocumentIndex
from ..search.services import DocumentService
from .schemas import CommitIndexRecordRead
from .services import CommitIndexOutcome


@dataclass(frozen=True)
class MarkdownChange:
    """Markdown que el commit va a escribir, con su revisión esperada."""

    path: str
    content: str
    expected_content_hash: str | None = None


@dataclass(frozen=True)
class ContentCommitResult:
    """Resultado con el estado independiente de cada índice."""

    scope: str
    repo_ref: str
    workspace_id: int | None
    commit_sha: str
    document_index_status: str
    commit_artifact_status: str
    artifacts: tuple[CommitIndexRecordRead, ...] = field(default_factory=tuple)
    paths: tuple[str, ...] = field(default_factory=tuple)


class MarkdownIndexer(Protocol):
    async def prepare(
        self, sources: Sequence[MarkdownSource]
    ) -> list[PreparedDocumentIndex]: ...

    async def persist(
        self,
        prepared: Sequence[PreparedDocumentIndex],
        *,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        commit_sha: str,
        db,
    ) -> str: ...


class CommitIndexer(Protocol):
    async def index_commit(
        self,
        bundle: CommitBundle,
        *,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        context: CommitContext | None,
        db,
    ) -> CommitIndexOutcome: ...


class CommitCoordinator:
    """Ejecuta el commit de contenido en el orden que exige el contrato."""

    def __init__(
        self,
        git: GitService,
        markdown_indexer: MarkdownIndexer,
        commit_indexer: CommitIndexer,
        events: list[str] | None = None,
        git_factory: Callable[[str], GitService] | None = None,
    ) -> None:
        self._git = git
        self._markdown = markdown_indexer
        self._commits = commit_indexer
        self._git_factory = git_factory
        self.events = events if events is not None else []

    async def commit_content(
        self,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        changes: Sequence[MarkdownChange],
        git_message: str,
        context: CommitContext,
        db=None,
    ) -> ServiceResult[ContentCommitResult]:
        """Actualiza, confirma e indexa; nunca deja vectores huérfanos."""
        git = self._git_for(repo_ref)
        if not changes:
            return None, CommitFailedError("There is no content to commit.")

        previous: dict[str, Optional[str]] = {}
        written: dict[str, Optional[str]] = {}
        try:
            with git.writer.write():
                for change in changes:
                    path = git.relative_path(change.path)
                    exists = git.exists(path)
                    previous[path] = git.read(path) if exists else None
                    if change.expected_content_hash and exists:
                        if git.content_hash(path) != change.expected_content_hash:
                            return None, RevisionConflictError(
                                f"The document '{path}' changed since it was prepared."
                            )
                    git.write_atomic(path, change.content)
                    written[path] = previous[path]
        except Exception as exc:  # noqa: BLE001 — restaura lo ya escrito
            self._restore(git, written)
            return None, CommitFailedError(
                str(exc) or "The document could not be written."
            )
        self.events.append("update_docs")

        sources = [
            MarkdownSource(
                document=DocumentService(git).read_document(change.path),
                content=change.content,
            )
            for change in changes
        ]
        try:
            prepared = await self._markdown.prepare(sources)
        except Exception:  # noqa: BLE001 — el fallo de índice no revierte Git
            prepared = [
                PreparedDocumentIndex(
                    path=source.document.path,
                    document_id=source.document.id,
                    content=source.content,
                    content_hash=source.document.content_hash,
                    status=INDEX_STALE,
                    reason_codes=("INDEX_FAILED",),
                )
                for source in sources
            ]

        try:
            with git.writer.write():
                stale = [
                    change
                    for change in changes
                    if not self._keeps_content(git, change.path, change.content)
                ]
                if stale:
                    self._restore(
                        git,
                        {
                            git.relative_path(change.path): previous[
                                git.relative_path(change.path)
                            ]
                            for change in changes
                            if self._keeps_content(git, change.path, change.content)
                        },
                    )
                    return None, RevisionConflictError(
                        f"The document '{git.relative_path(stale[0].path)}' changed "
                        "before the commit could be created."
                    )
                commit = git.commit(
                    paths=[change.path for change in changes],
                    message=git_message,
                    context=context,
                )
        except Exception as exc:  # noqa: BLE001 — se traduce a error de dominio
            self._restore(git, previous)
            return None, CommitFailedError(str(exc) or "The commit failed.")
        self.events.append("git_commit")

        return await self._publish(
            git=git,
            prepared=prepared,
            commit_sha=commit.commit,
            scope=scope,
            repo_ref=repo_ref,
            workspace_id=workspace_id,
            context=context,
            paths=tuple(change.path for change in changes),
            db=db,
        )

    async def index_existing(
        self,
        *,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        paths: Sequence[str],
        commit_sha: str,
        context: CommitContext,
        db=None,
    ) -> ServiceResult[ContentCommitResult]:
        """Publica índices de un commit ya confirmado, sin crear otro.

        Se usa para recuperar una aprobación cuyo commit Git existe pero cuya
        indexación o persistencia no se completó. Lee el contenido confirmado
        del mismo SHA; nunca vuelve a escribir ni a confirmar el corpus.
        """
        git = self._git_for(repo_ref)
        if not paths:
            return None, CommitFailedError("There is no content to index.")
        reader = DocumentService(git)
        sources = [
            MarkdownSource(
                document=reader.read_document(path),
                content=reader.read_content(path),
            )
            for path in paths
        ]
        try:
            prepared = await self._markdown.prepare(sources)
        except Exception:  # noqa: BLE001 — el commit ya existe
            prepared = [
                PreparedDocumentIndex(
                    path=source.document.path,
                    document_id=source.document.id,
                    content=source.content,
                    content_hash=source.document.content_hash,
                    status=INDEX_STALE,
                    reason_codes=("INDEX_FAILED",),
                )
                for source in sources
            ]
        return await self._publish(
            git=git,
            prepared=prepared,
            commit_sha=commit_sha,
            scope=scope,
            repo_ref=repo_ref,
            workspace_id=workspace_id,
            context=context,
            paths=tuple(paths),
            db=db,
        )

    async def _publish(
        self,
        *,
        git: GitService,
        prepared: Sequence[PreparedDocumentIndex],
        commit_sha: str,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        context: CommitContext,
        paths: tuple[str, ...],
        db,
    ) -> ServiceResult[ContentCommitResult]:
        """Activa los dos índices de un commit que ya está confirmado."""
        document_status = INDEX_READY
        try:
            persisted = await self._markdown.persist(
                prepared,
                scope=scope,
                repo_ref=repo_ref,
                workspace_id=workspace_id,
                commit_sha=commit_sha,
                db=db,
            )
            document_status = persisted or INDEX_STALE
        except Exception:  # noqa: BLE001 — el commit ya existe
            document_status = INDEX_STALE

        bundle = git.commit_bundle(commit_sha)
        try:
            outcome = await self._commits.index_commit(
                bundle,
                scope=scope,
                repo_ref=repo_ref,
                workspace_id=workspace_id,
                context=context,
                db=db,
            )
        except Exception:  # noqa: BLE001 — el commit ya existe
            outcome = CommitIndexOutcome(
                status=INDEX_STALE, reason_codes=("INDEX_FAILED",)
            )

        return (
            ContentCommitResult(
                scope=scope,
                repo_ref=repo_ref,
                workspace_id=workspace_id,
                commit_sha=commit_sha,
                document_index_status=document_status,
                commit_artifact_status=outcome.status,
                artifacts=outcome.artifacts,
                paths=paths,
            ),
            None,
        )

    def _git_for(self, repo_ref: str) -> GitService:
        if self._git_factory is None:
            return self._git
        return self._git_factory(repo_ref)

    def _keeps_content(self, git: GitService, path: str, content: str) -> bool:
        """¿El archivo conserva exactamente el contenido que se escribió?"""
        if not git.exists(path):
            return False
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        return git.content_hash(path) == digest

    def _restore(self, git: GitService, previous: dict[str, Optional[str]]) -> None:
        # Un intento fallido no puede dejar rutas preparadas en el índice:
        # un commit posterior las arrastraría aunque el documento no se haya
        # confirmado.
        try:
            git.unstage(previous)
        except Exception:  # noqa: BLE001 — restaurar es best-effort
            pass
        for path, content in previous.items():
            try:
                if content is None:
                    target = git.resolve_path(path)
                    if target.exists():
                        target.unlink()
                else:
                    git.write_atomic(path, content)
            except Exception:  # noqa: BLE001 — restaurar es best-effort
                continue
