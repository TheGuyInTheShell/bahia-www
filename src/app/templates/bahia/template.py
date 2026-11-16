"""Vistas de la app bahía.

Cada vista es de **solo lectura** y exige el permiso `bahia.read`. El acceso
lo resuelve el RBAC: un rol con el permiso ve la app entera y un rol sin
él no la ve. Ninguna vista muta datos.

Bahía compone el shell común de `layouts/panel.html`: las páginas solo
aportan su bloque `content`, y los assets compartidos se inyectan desde Python
con `page_assets`. El menú y sus etiquetas salen de `MenuService` y de los
catálogos JSON de traducciones, no de listas hardcodeadas en el layout.
"""

from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Template
from core.security.shield import Shield

from src.app.context.page_assets import page_assets
from src.domain.services.bahia_observability import BahiaObservabilityService
from src.domain.services.menu import MenuService

#: Permiso que abre la app.
BAHIA_PERMISSION = "bahia.read"


async def bahia_menu(request: Request, menu_service: MenuService) -> str:
    """Menú lateral de Bahía, ya filtrado por permisos y traducido."""
    return await menu_service.get_menu_component(request, app="bahia")


@Services(MenuService, BahiaObservabilityService)
@Shield.register(context="Bahia WEB")
class BahiaTemplate(Template):
    """Raíz de la app: resumen de la plataforma."""

    MenuService: MenuService
    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Resumen de la plataforma.",
    )
    @page_assets
    async def bahia_index(self, request: Request) -> HTMLResponse:
        """Resumen: cifras, workspaces, comandos y sesiones."""
        overview, _ = await self.BahiaObservabilityService.overview()
        workspaces, _ = await self.BahiaObservabilityService.list_workspaces(limit=6)
        commands, _ = await self.BahiaObservabilityService.list_commands(limit=6)
        sessions, _ = await self.BahiaObservabilityService.list_sessions(limit=6)

        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/overview.html",
            context={
                "request": request,
                "menu": await bahia_menu(request, self.MenuService),
                "overview": overview,
                "workspaces": workspaces.items if workspaces else [],
                "commands": commands.items if commands else [],
                "sessions": sessions.items if sessions else [],
            },
        )
