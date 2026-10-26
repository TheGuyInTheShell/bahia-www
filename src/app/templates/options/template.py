from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get, Services
from core.lib.register import Template
from core.security.csrf.csrf import CSRF
from core.security.shield import Shield
from core.services.ui.enqueue_css import CssSite, Style, enqueue_css
from core.services.ui.enqueue_js import Script, Site, enqueue_js
from src.domain.services.menu import MenuService


@Services(MenuService)
@Shield.register(context="Options administration")
class OptionsTemplate(Template):
    MenuService: MenuService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name="options",
        action="read",
        type="template",
        description="Manage system options.",
    )
    @enqueue_css(
        css_tag=str(Style(href="/app-static/css/app.css", type="text/css", media="all")),
        position=CssSite.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/includes/toast.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/pages/options.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    # Load the app's single Alpine runtime last so panel directives are initialized.
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/index.js", type="module", defer=True)),
        position=Site.BODY_AFTER,
    )
    @CSRF()
    async def index(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="pages/options/index.html",
            context={
                "request": request,
                "app": "options",
                "app_name": "Opciones",
                "menu": await self.MenuService.get_menu_component(request, app="options"),
            },
        )
