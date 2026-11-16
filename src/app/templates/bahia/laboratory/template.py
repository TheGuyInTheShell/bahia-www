"""Laboratorio de comandos desde el panel de bah-ia.

La página es una consola de prueba: los chats, las ejecuciones y las trazas
viven solo en la sesión del navegador. Las peticiones usan la sesión por cookie
del panel y el mismo contrato de comandos que la extensión.
"""

from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Template
from core.security.csrf.csrf import CSRF
from core.security.shield import Shield
from core.services.ui.enqueue_js import Script, Site, enqueue_js

from src.app.context.page_assets import page_assets
from src.domain.services.menu import MenuService

from ..template import BAHIA_PERMISSION, bahia_menu


@Services(MenuService)
@Shield.register(context="Bahia WEB")
class BahiaLaboratoryTemplate(Template):
    """Consola de prueba de los comandos de Knowledge."""

    MenuService: MenuService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Laboratorio de prueba de los comandos de Knowledge.",
    )
    @page_assets
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/bahia-laboratory.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.HEAD,
    )
    @CSRF()
    async def laboratory(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/laboratory.html",
            context={
                "request": request,
                "menu": await bahia_menu(request, self.MenuService),
            },
        )
