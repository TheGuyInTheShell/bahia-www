"""Service: observabilidad de la app bahía.

Agrega la información que el panel necesita y que vive en almacenes
distintos. La unión se hace en memoria por identificador: las tres bases
no comparten tablas y no admiten joins entre sí.

La superficie es de **solo lectura**. El panel no muta nada: no crea
workspaces, no edita documentos y no toca permisos.
"""

import hashlib
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_workspaces_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service
from src.modules.documents.errors import DocumentNotFoundError
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.documents.git.services import GitService
from src.modules.users.services import UsersService
from src.modules.workspaces.command.schemas import CommandLogPage
from src.modules.workspaces.command.services import CommandLogService
from src.modules.workspaces.workspace.services import WorkspaceService

from ..repository.bahia_observability import BahiaObservabilityRepository
from ..schemas.bahia_observability import (
    BahiaOverview,
    CommitEntry,
    FileContent,
    FileDiff,
    FileEntry,
    FileHistory,
    FileTree,
    SessionOverview,
    SessionPage,
    WorkspaceOverview,
    WorkspacePage,
)


@Repositories(BahiaObservabilityRepository)
@Services(CommandLogService, WorkspaceService, UsersService)
class BahiaObservabilityService(Service):
    """Lecturas agregadas para el panel de administración."""

    BahiaObservabilityRepository: BahiaObservabilityRepository
    CommandLogService: CommandLogService
    WorkspaceService: WorkspaceService
    UsersService: UsersService

    def __init__(self) -> None:
        super().__init__()
        self._locator = RepositoryLocator()

    # --- Resumen ----------------------------------------------------------

    @injectable
    @handle_service_errors
    async def overview(
        self,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[BahiaOverview]:
        """Cifras de la plataforma."""
        workspaces = await self.BahiaObservabilityRepository.count_workspaces(db=db)
        by_status = (
            await self.BahiaObservabilityRepository.count_workspaces_by_status(db=db)
        )
        sessions = await self.BahiaObservabilityRepository.count_active_sessions(db=db)
        users_with_actors = (
            await self.BahiaObservabilityRepository.count_users_with_actors(db=db)
        )
        commands = await self.BahiaObservabilityRepository.count_commands(db=db)
        commands_by_status = (
            await self.BahiaObservabilityRepository.count_commands_by_status(db=db)
        )
        documents = await self.BahiaObservabilityRepository.count_documents(db=db)

        return (
            BahiaOverview(
                workspaces=workspaces,
                workspaces_by_status=by_status,
                active_sessions=sessions,
                users_with_actors=users_with_actors,
                commands=commands,
                commands_by_status=commands_by_status,
                documents=documents,
            ),
            None,
        )

    # --- Workspaces -------------------------------------------------------

    @injectable
    @handle_service_errors
    async def list_workspaces(
        self,
        limit: int = 25,
        offset: int = 0,
        include_archived: bool = True,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[WorkspacePage]:
        """Workspaces con su número de miembros y sesiones abiertas."""
        rows = await self.BahiaObservabilityRepository.list_workspaces_with_counts(
            limit=limit,
            offset=offset,
            include_archived=include_archived,
            db=db,
        )
        total = await self.BahiaObservabilityRepository.count_workspaces(
            include_archived=include_archived, db=db
        )
        items = [WorkspaceOverview(**row) for row in rows]
        return WorkspacePage(items=items, total=total, limit=limit, offset=offset), None

    # --- Sesiones y Actores ------------------------------------------------

    @injectable
    @handle_service_errors
    async def list_sessions(
        self,
        limit: int = 25,
        offset: int = 0,
        workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[SessionPage]:
        """Sesiones abiertas con su Actor y el usuario que las dirige.

        El Actor es contextual: el que la sesión tiene seleccionado es el
        que aparece, no el último definido ni el primero del workspace.
        """
        rows = await self.BahiaObservabilityRepository.list_active_sessions(
            limit=limit, offset=offset, workspace_id=workspace_id, db=db
        )
        total = await self.BahiaObservabilityRepository.count_active_sessions(
            workspace_id=workspace_id, db=db
        )

        items = [SessionOverview(**row) for row in rows]
        await self._enrich_with_users(items)
        return SessionPage(items=items, total=total, limit=limit, offset=offset), None

    async def _enrich_with_users(self, items: list[SessionOverview]) -> None:
        """Añade nombre, usuario y rol a partir de la base de identidad."""
        if not items:
            return
        user_ids = sorted({item.user_id for item in items})
        users, error = await self.UsersService.get_by_ids(user_ids)
        if error or not users:
            return
        by_id = {int(user.id): user for user in users}
        for item in items:
            user = by_id.get(item.user_id)
            if user is None:
                continue
            item.user_username = user.username
            item.user_full_name = user.full_name
            item.user_role = user.role

    # --- Comandos ---------------------------------------------------------

    @injectable
    @handle_service_errors
    async def list_commands(
        self,
        workspace_id: int | None = None,
        user_id: int | None = None,
        command: str | None = None,
        status: str | None = None,
        source: str | None = None,
        since: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[CommandLogPage]:
        """Log de comandos, de la más reciente a la más antigua."""
        return await self.CommandLogService.list_entries(
            workspace_id=workspace_id,
            user_id=user_id,
            command=command,
            status=status,
            source=source,
            since=since,
            limit=limit,
            offset=offset,
            db=db,
        )

    @injectable
    @handle_service_errors
    async def list_command_names(
        self,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[list[str]]:
        """Comandos registrados, para poblar el filtro del log."""
        names = await self.BahiaObservabilityRepository.list_distinct_commands(db=db)
        return names, None

    # --- Archivos ---------------------------------------------------------

    def _git_for(self, repo_ref: str) -> GitService:
        """Servicio Git del repositorio referenciado."""
        root = self._locator.resolve(repo_ref)
        return GitService(root, repo_id=repo_ref)

    async def _resolve_repo_ref(
        self,
        workspace_id: int | None,
        db: AsyncSession,
    ) -> tuple[str, str, int | None]:
        """Referencia del repositorio, su ámbito y el workspace, si aplica."""
        if workspace_id is None:
            return self._locator.knowledge_ref(), "knowledge", None

        workspace, error = await self.WorkspaceService.get_workspace(
            workspace_id, db=db
        )
        if error or workspace is None:
            return "", "", workspace_id
        return workspace.repo_ref, "workspace", workspace_id

    @injectable
    @handle_service_errors
    async def list_files(
        self,
        workspace_id: int | None = None,
        prefix: str = "",
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[FileTree]:
        """Documentos Markdown del repositorio indicado.

        Sin workspace, el alcance es el corpus global de Knowledge.
        """
        repo_ref, scope, resolved_workspace = await self._resolve_repo_ref(
            workspace_id, db=db
        )
        if not repo_ref:
            return (
                FileTree(repo_ref="", scope=scope, workspace_id=resolved_workspace, entries=[]),
                None,
            )

        git = self._git_for(repo_ref)
        entries: list[FileEntry] = []
        for path in git.list_documents(prefix):
            try:
                content = git.read(path)
            except Exception:  # noqa: BLE001 — un archivo ilegible no corta la lista
                continue
            entries.append(
                FileEntry(
                    path=path,
                    title=_title_of(content, path),
                    size=len(content.encode("utf-8")),
                    commit=git.head_commit_for(path),
                    content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    index_status="ready",
                )
            )

        return (
            FileTree(
                repo_ref=repo_ref,
                scope=scope,
                workspace_id=resolved_workspace,
                entries=entries,
            ),
            None,
        )

    @injectable
    @handle_service_errors
    async def read_file(
        self,
        workspace_id: int | None,
        path: str,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[FileContent]:
        """Vista previa de un documento del corpus."""
        repo_ref, _scope, _workspace = await self._resolve_repo_ref(workspace_id, db=db)
        if not repo_ref:
            return None, DocumentNotFoundError()

        git = self._git_for(repo_ref)
        content = git.read(path)
        limit = settings.ADMIN_PREVIEW_MAX_CHARS
        truncated = len(content) > limit

        return (
            FileContent(
                path=git.relative_path(path),
                content=content[:limit],
                truncated=truncated,
                commit=git.head_commit_for(git.relative_path(path)),
                content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                index_status="ready",
            ),
            None,
        )

    @injectable
    @handle_service_errors
    async def file_history(
        self,
        workspace_id: int | None,
        path: str,
        limit: int = 20,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[FileHistory]:
        """Revisiones de un documento."""
        repo_ref, _scope, _workspace = await self._resolve_repo_ref(workspace_id, db=db)
        if not repo_ref:
            return None, DocumentNotFoundError()

        git = self._git_for(repo_ref)
        relative = git.relative_path(path)
        result = git._run(
            "log",
            f"-{limit}",
            "--format=%H%x1f%an%x1f%aI%x1f%s",
            "--",
            relative,
            check=False,
        )
        entries: list[CommitEntry] = []
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            parts = line.split("\x1f")
            if len(parts) < 4:
                continue
            entries.append(
                CommitEntry(
                    commit=parts[0],
                    short_commit=parts[0][:8],
                    author=parts[1],
                    date=_parse_iso(parts[2]),
                    message=parts[3],
                )
            )

        return FileHistory(path=relative, entries=entries), None

    @injectable
    @handle_service_errors
    async def file_diff(
        self,
        workspace_id: int | None,
        path: str,
        base_commit: str = "",
        head_commit: str = "",
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[FileDiff]:
        """Diff entre dos revisiones de un documento."""
        repo_ref, _scope, _workspace = await self._resolve_repo_ref(workspace_id, db=db)
        if not repo_ref:
            return None, DocumentNotFoundError()

        git = self._git_for(repo_ref)
        result = git.diff(path, base_commit=base_commit, head_commit=head_commit)
        return (
            FileDiff(
                path=result.path,
                diff=result.diff,
                base_commit=result.base_commit,
                head_commit=result.head_commit,
            ),
            None,
        )


def _title_of(content: str, fallback: str) -> str:
    """Título de un documento: el del frontmatter o el primer encabezado."""
    from src.modules.documents.search.services import document_title

    return document_title(content, fallback=fallback)


def _parse_iso(value: str) -> Optional[datetime]:
    """Fecha ISO de un commit."""
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
