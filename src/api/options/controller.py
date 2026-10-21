from typing import Optional, cast

from core.lib.decorators import Get, Post, Put
from core.lib.register import Controller
from core.security.shield import Shield
from core.lib.decorators.services import Services
from core.lib.http.errors import error_response

from src.modules.options.services import OptionsService
from src.modules.options.schemas import CreateOption
from src.modules.options.schemas import Option


@Shield.register(context="Options API")
@Services(OptionsService)
class OptionsController(Controller):
    OptionsService: OptionsService

    @Get("/")
    @Shield.need(
        name="read.option",
        action="read",
        type="endpoint",
        description="Fetch options by context, commonly used to read a platform-wide setting.",
    )
    async def get_options(self, context: Optional[str] = None) -> list[Option]:
        return await self.OptionsService.list_options(context)

    @Post("/")
    @Shield.need(
        name="create.option",
        action="create",
        type="endpoint",
        description="Store a new platform option (e.g., a default workspace visibility)",
    )
    async def create_option(
        self, payload: CreateOption
    ):
        return await self.OptionsService.create_options(
            payload.name, payload.context, payload.value
        )

    @Put("/id/{id}")
    @Shield.need(
        name="update.option",
        action="update",
        type="endpoint",
        description="Update an existing platform option",
    )
    async def update_option(self, id: str, payload: CreateOption) -> Option:
        result = await self.OptionsService.update_option(
            int(id), payload.name, payload.context, payload.value
        )
        if result is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Option not found")
        return result