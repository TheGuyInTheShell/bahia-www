"""Vista del log de comandos de la app bahía.

Muestra qué comandos han entrado, su origen y su estado. No muestra el
cuerpo del mensaje ni el razonamiento del modelo: el log describe la
acción y el resultado, no la conversación.
"""

from datetime import datetime, timedelta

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
class BahiaCommandsTemplate(Template):
    """Log de comandos entrantes."""

    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Log de los comandos que han entrado en el sistema.",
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
    async def bahia_commands(self, request: Request) -> HTMLResponse:
        """Log filtrado por comando, estado, origen y ventana temporal."""
        params = request.query_params
        command = params.get("command") or None
        status = params.get("status") or None
        source = params.get("source") or None
        window = params.get("window", "24h")

        since = _window_start(window)
        page, _ = await self.BahiaObservabilityService.list_commands(
            command=command,
            status=status,
            source=source,
            since=since,
            limit=100,
        )
        names, _ = await self.BahiaObservabilityService.list_command_names()

        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/commands.html",
            context={
                "request": request,
                "nav_active": "bahia.commands",
                "commands": page.items if page else [],
                "total": page.total if page else 0,
                "command_names": names or [],
                "selected_command": command or "",
                "selected_status": status or "",
                "selected_source": source or "",
                "selected_window": window,
            },
        )


def _window_start(window: str) -> datetime | None:
    """Inicio de la ventana temporal del filtro."""
    now = datetime.utcnow()
    if window == "1h":
        return now - timedelta(hours=1)
    if window == "7d":
        return now - timedelta(days=7)
    if window == "30d":
        return now - timedelta(days=30)
    if window == "all":
        return None
    return now - timedelta(hours=24)
