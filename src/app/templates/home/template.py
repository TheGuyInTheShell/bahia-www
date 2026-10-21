"""
Template controller para el selector de apps (/home).

Estilo Odoo: landing autenticada con tiles por app (settings, options...).
Una app es cualquier raíz del menú con children en MenuShields,
así que el selector es extensible sin tocar este controller.
"""

from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get, Services
from core.lib.register import Template
from core.services.ui.enqueue_js import enqueue_js, Site, Script
from core.services.ui.enqueue_css import enqueue_css, CssSite, Style
from core.security.shield import Shield

from src.domain.services.menu import MenuService


@Services(MenuService)
@Shield.register(context="WEB")
class HomeTemplate(Template):
    """Controlador de templates para el selector de apps."""

    MenuService: "MenuService"

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name="home",
        action="read",
        type="template",
        description="Selector de apps de la aplicación",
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
    async def home(self, request: Request) -> HTMLResponse:
        """Renderiza el selector de apps según los permisos del rol."""
        return self.templates.TemplateResponse(
            request,
            name="pages/home/index.html",
            context={
                "request": request,
                "apps": await self.MenuService.get_apps(request),
            },
        )
