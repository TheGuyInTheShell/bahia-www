"""Vistas de la app bahía.

Cada vista es de **solo lectura** y exige el permiso `bahia.read`. El acceso
lo resuelve el RBAC: un rol con el permiso ve la app entera y un rol sin
él no la ve. Ninguna vista muta datos.
"""

from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Template
from core.security.shield import Shield
from core.services.ui.enqueue_css import CssSite, Style, enqueue_css
from core.services.ui.enqueue_js import Script, Site, enqueue_js

from src.domain.services.bahia_observability import BahiaObservabilityService

#: Permiso que abre la app.
BAHIA_PERMISSION = "bahia.read"


@Services(BahiaObservabilityService)
@Shield.register(context="Bahia WEB")
class BahiaTemplate(Template):
    """Raíz de la app: resumen de la plataforma."""

    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Resumen de la plataforma.",
    )
    @enqueue_css(
        css_tag=str(
            Style(href="/app-static/css/app.css", type="text/css", media="all")
        ),
        position=CssSite.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
        position=Site.HEAD,
    )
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
                "nav_active": "bahia.overview",
                "overview": overview,
                "workspaces": workspaces.items if workspaces else [],
                "commands": commands.items if commands else [],
                "sessions": sessions.items if sessions else [],
            },
        )
