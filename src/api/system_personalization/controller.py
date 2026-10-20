from fastapi import HTTPException, status

from core.lib.decorators import Get, Put, Post, Services
from core.lib.register import Controller
from core.security.shield import Shield
from src.api.system_personalization.types import (
    PersonalizationPayload,
    PersonalizationResponse,
)
from src.domain.services.system_personalization import SystemPersonalizationService


@Shield.register(context="UsersAPI")
@Services(SystemPersonalizationService)
class SystemPersonalizationController(Controller):
    SystemPersonalizationService: SystemPersonalizationService

    @Get("/")
    @Shield.need(
        name="users.admin.read", action="read", type="endpoint",
        description="Read global system appearance",
    )
    async def get_settings(self) -> PersonalizationResponse:
        result, error = await self.SystemPersonalizationService.get_settings()
        if error:
            raise HTTPException(status_code=500, detail="Unable to load settings")
        return PersonalizationResponse(**result)

    @Put("/")
    @Shield.need(
        name="users.admin.read", action="read", type="endpoint",
        description="Update global system appearance",
    )
    async def save_settings(self, payload: PersonalizationPayload) -> PersonalizationResponse:
        names = [str(item.get("name", "")).strip().casefold() for item in payload.custom_palettes]
        if any(not name for name in names) or len(names) != len(set(names)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Custom palette names must be present and unique",
            )
        if payload.palette not in {"default", "ocean", "forest"} and payload.palette.casefold() not in names:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The selected palette must be predefined or saved",
            )
        result, error = await self.SystemPersonalizationService.save_settings(
            payload.model_dump()
        )
        if error:
            raise HTTPException(status_code=500, detail="Unable to save settings")
        return PersonalizationResponse(**result)

    @Post("/restore")
    @Shield.need(
        name="users.admin.read", action="read", type="endpoint",
        description="Restore default system appearance",
    )
    async def restore_defaults(self) -> PersonalizationResponse:
        result, error = await self.SystemPersonalizationService.restore_defaults()
        if error:
            raise HTTPException(status_code=500, detail="Unable to restore defaults")
        return PersonalizationResponse(**result)
