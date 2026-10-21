"""Vista de usuarios y su Actor activo de la app bahía.

Una fila por sesión abierta: quién dirige la sesión, en qué workspace y
con qué Actor. El Actor es contextual, así que el que se muestra es el
seleccionado en esa sesión.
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

from ..template import BAHIA_PERMISSION


@Services(BahiaObservabilityService)
@Shield.register(context="Bahia WEB")
class BahiaUsersTemplate(Template):
    """Usuarios con el Actor activo de cada sesión."""

    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Usuarios y el Actor activo de sus sesiones.",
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
    async def bahia_users(self, request: Request) -> HTMLResponse:
        """Listado de sesiones abiertas con su Actor."""
        workspace_id = request.query_params.get("workspace_id")
        page, _ = await self.BahiaObservabilityService.list_sessions(
            limit=100,
            workspace_id=int(workspace_id) if workspace_id else None,
        )
        workspaces, _ = await self.BahiaObservabilityService.list_workspaces(limit=100)

        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/users.html",
            context={
                "request": request,
                "nav_active": "bahia.users",
                "sessions": page.items if page else [],
                "total": page.total if page else 0,
                "workspaces": workspaces.items if workspaces else [],
                "selected_workspace": workspace_id or "",
            },
        )
