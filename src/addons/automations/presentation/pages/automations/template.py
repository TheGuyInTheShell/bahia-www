"""Template controller del panel de automatizaciones (spec 020, ui-shell.md)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Template
from core.security.csrf.csrf import CSRF
from core.security.shield import Shield
from core.services.ui.enqueue_css import CssSite, Style, enqueue_css
from core.services.ui.enqueue_js import Script, Site, enqueue_js

from src.addons.automations.domain.services import AutomationService
from src.domain.services.menu import MenuService

TEMPLATES_ROOT = "src/addons/automations/presentation/pages"


@Services(MenuService, AutomationService)
@Shield.register(context="AutomationsWEB")
class AutomationsTemplate(Template):
    MenuService: MenuService
    AutomationService: AutomationService

    def __init__(
        self,
        template_provider: Any,
        app: FastAPI,
        prefix: str,
        controllers_path: str,
        statics_prefix: str,
        statics_path: str,
    ) -> None:
        super().__init__(
            template_provider,
            app,
            prefix,
            controllers_path,
            statics_prefix,
            statics_path,
        )
        self.templates = Jinja2Templates(
            directory=["src/app/web", TEMPLATES_ROOT]
        )
        # El panel extiende layouts/panel.html → base.html, que usa los globals
        # que la app registra en su proveedor (`_injectable`, STATIC_URL, URL).
        # Se heredan en vez de repetirse para no desincronizarse del core.
        self.templates.env.globals.update(template_provider.env.globals)

    @Get("/", response_class=HTMLResponse, response_model=None)
    @Shield.need(
        name="automations.read",
        action="read",
        type="template",
        description="view automations panel",
    )
    @CSRF(["form"])
    @enqueue_css(
        css_tag=str(
            Style(href="/app-static/css/app.css", type="text/css", media="all")
        ),
        position=CssSite.HEAD,
    )
    # Addon CSS: `postcss({ extract })` pulls the CSS out of the JS bundle and
    # writes it separately to `web/out/css/automations.css`. It has to be
    # enqueued like any other asset; without this step the panel works and looks
    # unstyled, which is the silent failure this bundle came to close.
    @enqueue_css(        css_tag=str(
            Style(
                href="/automations-static/css/automations.css",
                type="text/css",
                media="all",
            )
        ),
        position=CssSite.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    # toastComponent que consume layouts/panel.html.
    @enqueue_js(
        js_tag=str(
            Script(src="/app-static/ts/includes/toast.js", type="module", defer=True)
        ),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(
            Script(
                src="/automations-static/ts/pages/editor.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.HEAD,
    )
    # Runtime Alpine de la app: una sola instancia para el panel y el editor.
    # Va el último a propósito — es quien llama a Alpine.start(), y los módulos
    # `defer` se evalúan en orden de documento: si arrancara antes, el evento
    # `alpine:init` ya habría pasado y los componentes quedarían sin registrar.
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/index.js", type="module", defer=True)),
        position=Site.BODY_AFTER,
    )
    async def automations_index(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="automations/index.html",
            context={
                "request": request,
                "app": "automations",
                "app_name": "Automatizaciones",
                "menu": await self.MenuService.get_menu_component(
                    request, app="automations"
                ),
            },
        )


__all__ = ["AutomationsTemplate"]
