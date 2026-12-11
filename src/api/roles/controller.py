"""
API controller for the roles module.

Directory → HTTP path:
    src/api/roles/controller.py → /api/v1/roles
"""
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.lib.decorators import Get, Put, Delete
from core.lib.register import Controller
from core.lib.decorators.services import Services
from core.database import get_async_db
from core.security.shield import Shield

from src.modules.roles.services import RolesService
from src.modules.roles.schemas import RSRoleWithStatsListPaginated, RQUpdateRole, RSRole
from src.modules.role_permissions.services import RolePermissionsService
from src.modules.role_permissions.schemas import RSRolePermissions, RQSyncPermissions
from src.modules.users.schemas import RSUserBasic
from src.modules.knowledge.area_access.schemas import (
    RoleKnowledgeAreas,
    RoleKnowledgeAreasUpdate,
)
from src.modules.knowledge.area_access.services import RoleKnowledgeAreaService


@Shield.register(context="RolesAPI")
@Services(RolesService, RolePermissionsService, RoleKnowledgeAreaService)
class RolesController(Controller):
    """
    JSON API endpoints for roles administration.

    GET  /           → list all roles with stats
    PUT  /{id}       → update role
    DELETE /{id}     → delete role
    GET  /{id}/permissions → list permissions for a role
    PUT  /{id}/permissions → sync permissions for a role
    GET  /{id}/users → list users with this role
    """

    RolesService: RolesService
    RolePermissionsService: RolePermissionsService
    RoleKnowledgeAreaService: RoleKnowledgeAreaService

    @Get("/", response_model=RSRoleWithStatsListPaginated)
    @Shield.need(
        name="roles.list",
        action="read",
        type="endpoint",
        description="List all roles with stats",
    )
    async def list_roles(
        self,
        request: Request,
        page: int = 1,
        page_size: int = 20,
        search: str = "",
        db: AsyncSession = Depends(get_async_db),
    ) -> RSRoleWithStatsListPaginated:
        result, error = await self.RolesService.get_all_roles(
            page=page,
            page_size=page_size,
            search=search,
        )
        if error:
            from core.lib.decorators.exceptions import BaseError
            from fastapi import HTTPException
            if isinstance(error, BaseError):
                raise error.to_http_exception(500)
            raise HTTPException(500, str(error))
        assert result is not None
        return result

    @Put("/{role_id}", response_model=RSRole)
    @Shield.need(
        name="roles.update",
        action="update",
        type="endpoint",
        description="Update a role",
    )
    async def update_role(
        self,
        role_id: int,
        payload: RQUpdateRole,
        db: AsyncSession = Depends(get_async_db),
    ) -> RSRole:
        result, error = await self.RolesService.update_role(role_id=role_id, payload=payload)
        if error:
            from core.lib.decorators.exceptions import BaseError
            from fastapi import HTTPException
            if isinstance(error, BaseError):
                raise error.to_http_exception(500)
            raise HTTPException(500, str(error))
        assert result is not None
        return result

    @Delete("/{role_id}")
    @Shield.need(
        name="roles.delete",
        action="delete",
        type="endpoint",
        description="Delete a role",
    )
    async def delete_role(
        self,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        result, error = await self.RolesService.delete_role(role_id=role_id)
        if error:
            from core.lib.decorators.exceptions import BaseError
            from fastapi import HTTPException
            if isinstance(error, BaseError):
                raise error.to_http_exception(500)
            raise HTTPException(500, str(error))
        return {"success": True}

    @Get("/{role_id}/permissions", response_model=RSRolePermissions)
    @Shield.need(
        name="roles.detail",
        action="read",
        type="endpoint",
        description="Get permissions for a role",
    )
    async def get_role_permissions(
        self,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> RSRolePermissions:
        result = await self.RolePermissionsService.get_role_permissions(role_id=role_id)
        return result

    @Put("/{role_id}/permissions", response_model=RSRolePermissions)
    @Shield.need(
        name="roles.permissions.update",
        action="update",
        type="endpoint",
        description="Sync permissions for a role",
    )
    async def sync_role_permissions(
        self,
        role_id: int,
        payload: RQSyncPermissions,
        db: AsyncSession = Depends(get_async_db),
    ) -> RSRolePermissions:
        result = await self.RolePermissionsService.sync_role_permissions(
            role_id=role_id,
            permission_ids=payload.permission_ids,
        )
        return result

    @Get("/{role_id}/knowledge-areas", response_model=RoleKnowledgeAreas)
    @Shield.need(
        name="roles.detail",
        action="read",
        type="endpoint",
        description="Get Knowledge areas assigned to a role",
    )
    async def get_role_knowledge_areas(
        self, role_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> RoleKnowledgeAreas:
        role, error = await self.RolesService.get_role_by_id(role_id)
        if error:
            raise error.to_http_exception()
        if role is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Role not found.")
        result, error = await self.RoleKnowledgeAreaService.get_role_areas(role_id)
        if error:
            raise error.to_http_exception()
        assert result is not None
        return result

    @Put("/{role_id}/knowledge-areas", response_model=RoleKnowledgeAreas)
    @Shield.need(
        name="roles.permissions.update",
        action="update",
        type="endpoint",
        description="Assign Knowledge areas to a role",
    )
    async def sync_role_knowledge_areas(
        self,
        role_id: int,
        payload: RoleKnowledgeAreasUpdate,
        db: AsyncSession = Depends(get_async_db),
    ) -> RoleKnowledgeAreas:
        role, error = await self.RolesService.get_role_by_id(role_id)
        if error:
            raise error.to_http_exception()
        if role is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Role not found.")
        result, error = await self.RoleKnowledgeAreaService.replace_role_areas(
            role_id, payload.area_ids
        )
        if error:
            raise error.to_http_exception()
        assert result is not None
        return result

    @Get("/{role_id}/users", response_model=list[RSUserBasic])
    @Shield.need(
        name="roles.users",
        action="read",
        type="endpoint",
        description="List users with this role",
    )
    async def get_role_users(
        self,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[RSUserBasic]:
        result, error = await self.RolesService.get_all_users_by_role(role_id=role_id)
        if error:
            from core.lib.decorators.exceptions import BaseError
            from fastapi import HTTPException
            if isinstance(error, BaseError):
                raise error.to_http_exception(500)
            raise HTTPException(500, str(error))
        return result or []  # type: ignore[return-value]
