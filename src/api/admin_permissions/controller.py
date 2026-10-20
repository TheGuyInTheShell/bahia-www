"""
API controller for listing available permissions.

Directory → HTTP path:
    src/api/admin_permissions/controller.py → /api/v1/admin-permissions
"""
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.lib.decorators import Get
from core.lib.register import Controller
from core.lib.decorators.services import Services
from core.database import get_async_db
from core.security.shield import Shield

from src.modules.permissions.services import PermissionsService
from src.modules.permissions.schemas import PermissionPaginated


@Shield.register(context="AdminPermissionsAPI")
@Services(PermissionsService)
class AdminPermissionsController(Controller):
    """
    Read-only endpoints for browsing system permissions.

    GET  /  → paginated list of all permissions (with optional search + type filter)
    """

    PermissionsService: PermissionsService

    @Get("/", response_model=PermissionPaginated)
    @Shield.need(
        name="admin.permissions",
        action="read",
        type="endpoint",
        description="List all available system permissions",
    )
    async def list_permissions(
        self,
        request: Request,
        page: int = 1,
        page_size: int = 200,
        search: str = "",
        type_filter: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> PermissionPaginated:
        result = await self.PermissionsService.get_all_paginated(
            page=page,
            page_size=page_size,
            search=search,
            type_filter=type_filter,
        )
        return result
