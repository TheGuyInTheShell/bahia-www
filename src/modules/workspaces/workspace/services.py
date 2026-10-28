"""Service: ciclo de vida del Workspace.

Crear, listar, consultar, actualizar, archivar y restaurar. Archivar no
borra: conserva Git, historial y datos, oculta el workspace de los listados
normales y lo deja en solo lectura.
"""

import re
import unicodedata

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..authorization.services import AuthorizationService
from ..capabilities import CAPABILITY_OWNER, OWNER_CAPABILITIES
from ..exceptions import ValidationFailedError
from ..membership.repository import MembershipRepository
from .constants import (
    WORKSPACE_ACCESS_EDIT,
    WORKSPACE_ACCESS_READ,
    WORKSPACE_STATUS_ACTIVE,
    WORKSPACE_VISIBILITY_PRIVATE,
    WORKSPACE_VISIBILITY_PUBLIC,
)
from .corpus import WorkspaceCorpusProvisioner
from .exceptions import WorkspaceNotFoundError
from .repository import WorkspaceRepository
from .schemas import WorkspaceListItem, WorkspaceRead, WorkspaceUpdate


def slugify(value: str) -> str:
    """Slug estable y legible a partir del título."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only).strip("-").lower()
    return slug or "workspace"


@Repositories(WorkspaceRepository, MembershipRepository)
@Services(AuthorizationService, WorkspaceCorpusProvisioner)
class WorkspaceService(Service):
    WorkspaceRepository: WorkspaceRepository
    MembershipRepository: MembershipRepository
    AuthorizationService: AuthorizationService
    WorkspaceCorpusProvisioner: WorkspaceCorpusProvisioner

    @injectable
    @handle_service_errors
    async def create_workspace(
        self,
        owner_user_id: int,
        title: str,
        description: str = "",
        goals: str = "",
        visibility: str = WORKSPACE_VISIBILITY_PUBLIC,
        access_mode: str = WORKSPACE_ACCESS_READ,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        """Crea un workspace y convierte al creador en owner.

        El owner es una capacidad especial y única: la tiene el creator y
        nadie más.
        """
        if visibility not in (WORKSPACE_VISIBILITY_PUBLIC, WORKSPACE_VISIBILITY_PRIVATE):
            return None, ValidationFailedError("Invalid workspace visibility")
        if access_mode not in (WORKSPACE_ACCESS_READ, WORKSPACE_ACCESS_EDIT):
            return None, ValidationFailedError("Invalid workspace access mode")

        base_slug = slugify(title)
        slug = base_slug
        suffix = 2
        while await self.WorkspaceRepository.get_workspace_by_slug(slug, db=db):
            slug = f"{base_slug}-{suffix}"
            suffix += 1

        repo_ref = f"workspace/{slug}"
        _, provision_error = await self.WorkspaceCorpusProvisioner.provision(
            repo_ref, title, user_id=owner_user_id, db=db
        )
        if provision_error:
            return None, provision_error

        workspace = await self.WorkspaceRepository.create_workspace(
            slug=slug,
            title=title,
            description=description,
            goals=goals,
            visibility=visibility,
            access_mode=access_mode,
            owner_user_id=owner_user_id,
            repo_ref=repo_ref,
            db=db,
        )
        await self.MembershipRepository.create_membership(
            workspace_id=workspace.id,
            user_id=owner_user_id,
            capabilities=list(OWNER_CAPABILITIES),
            db=db,
        )
        return workspace, None

    @injectable
    @handle_service_errors
    async def list_workspaces(
        self,
        user_id: int,
        include_archived: bool = False,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[WorkspaceListItem]]:
        """Workspaces públicos activos y los privados con membership."""
        member_ids = await self.MembershipRepository.list_workspace_ids_for_user(
            user_id, db=db
        )
        items = await self.WorkspaceRepository.list_workspaces_for_user(
            member_ids, include_archived=include_archived, db=db
        )
        return items, None

    @injectable
    @handle_service_errors
    async def get_workspace(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        workspace = await self.WorkspaceRepository.get_workspace(workspace_id, db=db)
        if workspace is None:
            return None, WorkspaceNotFoundError()
        return workspace, None

    @injectable
    @handle_service_errors
    async def update_workspace(
        self,
        workspace_id: int,
        user_id: int,
        payload: WorkspaceUpdate,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        """Actualiza los datos del workspace. Solo el owner."""
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error

        data = payload.model_dump(exclude_none=True)
        if "visibility" in data and data["visibility"] not in (
            WORKSPACE_VISIBILITY_PUBLIC,
            WORKSPACE_VISIBILITY_PRIVATE,
        ):
            return None, ValidationFailedError("Invalid workspace visibility")
        if "access_mode" in data and data["access_mode"] not in (
            WORKSPACE_ACCESS_READ,
            WORKSPACE_ACCESS_EDIT,
        ):
            return None, ValidationFailedError("Invalid workspace access mode")
        if not data:
            return await self.get_workspace(workspace_id, db=db)

        updated = await self.WorkspaceRepository.update_workspace(
            workspace_id, data, db=db
        )
        if updated is None:
            return None, WorkspaceNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def archive_workspace(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        """Archiva el workspace: solo lectura, sin borrar nada."""
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error

        archived = await self.WorkspaceRepository.archive_workspace(workspace_id, db=db)
        if archived is None:
            return None, WorkspaceNotFoundError()
        return archived, None

    @injectable
    @handle_service_errors
    async def restore_workspace(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        """Restaura un workspace archivado y recupera su modo de acceso."""
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error

        workspace = await self.WorkspaceRepository.get_workspace(workspace_id, db=db)
        if workspace is None:
            return None, WorkspaceNotFoundError()
        if workspace.status == WORKSPACE_STATUS_ACTIVE:
            return None, ValidationFailedError("The workspace is not archived")

        restored = await self.WorkspaceRepository.restore_workspace(workspace_id, db=db)
        if restored is None:
            return None, WorkspaceNotFoundError()
        return restored, None
