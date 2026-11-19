from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_async_db
from core.lib.decorators import Get, Post, Put
from core.lib.decorators.services import Services
from core.lib.http.errors import api_error, correlation_id
from core.lib.register import Controller
from core.security.shield import Shield
from src.modules.platforms.services import PlatformsService
from src.modules.platforms.exceptions import PlatformManifestNotFoundError
from src.modules.users.services import UsersService


@Shield.register(context="Platform configuration API")
@Services(PlatformsService, UsersService)
class PlatformsController(Controller):
    PlatformsService: PlatformsService
    UsersService: UsersService

    @Get("/")
    @Shield.need(name="platforms.list", action="read", type="endpoint",
                 description="List global chat platform manifests.")
    async def list_manifests(self, request: Request, db: AsyncSession = Depends(get_async_db)):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.PlatformsService.list_manifests(db=db)
        if error:
            return api_error(error, correlation_id(request))
        return {"items": [item.model_dump(mode="json") for item in result or []]}

    @Post("/")
    @Shield.need(name="platforms.create", action="create", type="endpoint",
                 description="Create a draft global chat platform manifest.")
    async def create_manifest(self, request: Request, payload: dict,
                              db: AsyncSession = Depends(get_async_db)):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.PlatformsService.create_draft(payload, user_id, db=db)
        if error:
            return api_error(error, correlation_id(request))
        return result.model_dump(mode="json")

    @Post("/{manifest_id}/{version}/publish")
    @Shield.need(name="platforms.publish", action="update", type="endpoint",
                 description="Publish a validated global chat platform manifest.")
    async def publish_manifest(self, request: Request, manifest_id: str, version: str,
                               db: AsyncSession = Depends(get_async_db)):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.PlatformsService.publish(manifest_id, version, db=db)
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return {"ok": False, "reason": "manifest_not_found"}
        return result.model_dump(mode="json")

    @Put("/{manifest_id}/{version}")
    @Shield.need(name="platforms.edit", action="update", type="endpoint",
                 description="Edit the published chat platform manifest and archive its previous version.")
    async def edit_manifest(self, request: Request, manifest_id: str, version: str, payload: dict,
                            db: AsyncSession = Depends(get_async_db)):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.PlatformsService.edit_published(
            manifest_id, version, payload, user_id, db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return api_error(PlatformManifestNotFoundError(), correlation_id(request))
        return result.model_dump(mode="json")
