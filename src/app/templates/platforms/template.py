from fastapi import Request
from fastapi.responses import HTMLResponse
from core.lib.decorators import Get, Services
from core.lib.register import Template
from core.security.shield import Shield
from core.services.ui.enqueue_css import CssSite, Style, enqueue_css
from core.services.ui.enqueue_js import Script, Site, enqueue_js
from src.domain.services.menu import MenuService
from src.modules.platforms.services import PlatformsService


@Services(MenuService, PlatformsService)
@Shield.register(context="Platform administration")
class PlatformsTemplate(Template):
    MenuService: MenuService
    PlatformsService: PlatformsService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(name="platforms.manage", action="read", type="template",
                 description="Administrar plataformas de chat y sus manifiestos.")
    @enqueue_css(css_tag=str(Style(href="/app-static/css/app.css", type="text/css", media="all")),
                 position=CssSite.HEAD)
    @enqueue_js(js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
                position=Site.HEAD)
    @enqueue_js(js_tag=str(Script(src="/app-static/ts/pages/platforms.js", type="module", defer=True)),
                position=Site.BODY_AFTER)
    async def index(self, request: Request) -> HTMLResponse:
        items, _ = await self.PlatformsService.list_manifests()
        return self.templates.TemplateResponse(
            request,
            name="pages/platforms/index.html",
            context={
                "request": request,
                "menu": await self.MenuService.get_menu_component(request, app="platforms"),
                "manifests": [item.model_dump(mode="json") for item in items or []],
            },
        )
