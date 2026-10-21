"""Vista de workspaces de la app bahía."""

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
class BahiaWorkspacesTemplate(Template):
    """Workspaces creados y cuánta gente hay dentro."""

    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Workspaces con su número de miembros y sesiones.",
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
                "nav_active": "bahia.workspaces",
                "workspaces": page.items if page else [],
                "total": page.total if page else 0,
                "include_archived": include_archived,
            },
        )
