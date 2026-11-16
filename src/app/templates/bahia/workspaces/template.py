"""Vista de workspaces de la app bahía."""

from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Template
from core.security.shield import Shield

from src.app.context.page_assets import page_assets
from src.domain.services.bahia_observability import BahiaObservabilityService
from src.domain.services.menu import MenuService

from ..template import BAHIA_PERMISSION, bahia_menu


@Services(MenuService, BahiaObservabilityService)
@Shield.register(context="Bahia WEB")
class BahiaWorkspacesTemplate(Template):
    """Workspaces creados y cuánta gente hay dentro."""

    MenuService: MenuService
    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Workspaces con su número de miembros y sesiones.",
    )
    @page_assets
    async def bahia_workspaces(self, request: Request) -> HTMLResponse:
        """Listado de workspaces con su actividad."""
        include_archived = request.query_params.get("archived", "1") != "0"
        page, _ = await self.BahiaObservabilityService.list_workspaces(
            limit=50, include_archived=include_archived
        )

        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/workspaces.html",
            context={
                "request": request,
                "menu": await bahia_menu(request, self.MenuService),
                "workspaces": page.items if page else [],
                "total": page.total if page else 0,
                "include_archived": include_archived,
            },
        )
