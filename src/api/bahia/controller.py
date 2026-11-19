"""Controller API de bahía.

Superficie de solo lectura de la app bahía: cifras de la plataforma,
workspaces con su actividad, sesiones con su Actor, log de comandos y
exploración del corpus.

Todas las rutas exigen el permiso `bahia.read`: el acceso lo resuelve el
RBAC según el rol del usuario. Ninguna ruta muta datos.
"""

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.shield import Shield

from src.api.utils.auth import correlation_id
from src.api.utils.errors import api_error
from src.domain.schemas.bahia_observability import (
    BahiaOverview,
    FileContent,
    FileDiff,
    FileHistory,
    FileTree,
    SessionPage,
    WorkspacePage,
)
from src.domain.services.bahia_observability import BahiaObservabilityService


@Shield.register(context="Bahia API")
@Services(BahiaObservabilityService)
class BahiaController(Controller):
    BahiaObservabilityService: BahiaObservabilityService

    @Get("/overview", response_model=BahiaOverview)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Cifras de la plataforma.",
    )
    async def overview(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ) -> BahiaOverview | JSONResponse:
        result, error = await self.BahiaObservabilityService.overview(db=db)
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/workspaces", response_model=WorkspacePage)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Workspaces con su número de miembros y sesiones abiertas.",
    )
    async def list_workspaces(
        self,
        request: Request,
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        include_archived: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> WorkspacePage | JSONResponse:
        result, error = await self.BahiaObservabilityService.list_workspaces(
            limit=limit, offset=offset, include_archived=include_archived, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/sessions", response_model=SessionPage)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Sesiones abiertas con su Actor y el usuario que las dirige.",
    )
    async def list_sessions(
        self,
        request: Request,
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> SessionPage | JSONResponse:
        result, error = await self.BahiaObservabilityService.list_sessions(
            limit=limit, offset=offset, workspace_id=workspace_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/commands")
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Log de comandos entrantes con sus metadatos.",
    )
    async def list_commands(
        self,
        request: Request,
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        workspace_id: int | None = None,
        user_id: int | None = None,
        command: str | None = None,
        status: str | None = None,
        source: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ):
        result, error = await self.BahiaObservabilityService.list_commands(
            workspace_id=workspace_id,
            user_id=user_id,
            command=command,
            status=status,
            source=source,
            limit=limit,
            offset=offset,
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/files", response_model=FileTree)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Documentos Markdown del corpus de un workspace o del global.",
    )
    async def list_files(
        self,
        request: Request,
        workspace_id: int | None = None,
        prefix: str = "",
        db: AsyncSession = Depends(get_async_db),
    ) -> FileTree | JSONResponse:
        result, error = await self.BahiaObservabilityService.list_files(
            workspace_id=workspace_id, prefix=prefix, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/files/content", response_model=FileContent)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Vista previa de un documento del corpus.",
    )
    async def read_file(
        self,
        request: Request,
        path: str,
        workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> FileContent | JSONResponse:
        result, error = await self.BahiaObservabilityService.read_file(
            workspace_id=workspace_id, path=path, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/files/history", response_model=FileHistory)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Revisiones de un documento del corpus.",
    )
    async def file_history(
        self,
        request: Request,
        path: str,
        workspace_id: int | None = None,
        limit: int = Query(default=20, ge=1, le=100),
        db: AsyncSession = Depends(get_async_db),
    ) -> FileHistory | JSONResponse:
        result, error = await self.BahiaObservabilityService.file_history(
            workspace_id=workspace_id, path=path, limit=limit, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/files/diff", response_model=FileDiff)
    @Shield.need(
        name="bahia.read",
        action="read",
        type="endpoint",
        description="Diff entre dos revisiones de un documento del corpus.",
    )
    async def file_diff(
        self,
        request: Request,
        path: str,
        workspace_id: int | None = None,
        base_commit: str = "",
        head_commit: str = "",
        db: AsyncSession = Depends(get_async_db),
    ) -> FileDiff | JSONResponse:
        result, error = await self.BahiaObservabilityService.file_diff(
            workspace_id=workspace_id,
            path=path,
            base_commit=base_commit,
            head_commit=head_commit,
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
