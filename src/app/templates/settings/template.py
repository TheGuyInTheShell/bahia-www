from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from core.lib.decorators import Get, Services
from core.lib.register import Template
from core.services.ui.enqueue_js import enqueue_js, Site, Script
from core.services.ui.enqueue_css import enqueue_css, CssSite, Style
from core.security.csrf.csrf import CSRF
from core.security.shield import Shield

from src.domain.services.menu import MenuService
from src.modules.users.services import UsersService
from src.modules.users.meta.services import UsersMetaService
from ...context.page_assets import page_assets

@Services(MenuService, UsersService, UsersMetaService)
@Shield.register(context="WEB")
class SettingsTemplate(Template):
    """Controlador de templates para Settings."""

    MenuService: "MenuService"
    UsersService: "UsersService"
    UsersMetaService: "UsersMetaService"

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name="settings",
        action="read",
        type="template",
        description="view settings",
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
    @CSRF()
    async def settings_index(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="pages/settings/index.html",
            context={
                "request": request,
                "app": "settings",
                "app_name": "Settings",
                "menu": await self.MenuService.get_menu_component(request, app="settings"),
            },
        )

    @Get("/profile", response_class=HTMLResponse, response_model=None)
    @Shield.need(
        name="profile",
        action="read",
        type="template",
        description="view profile",
    )
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/settings/profile.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    @page_assets
    @CSRF()
    async def profile(self, request: Request) -> HTMLResponse | RedirectResponse:
        user, _ = await self.UsersService.get_current_user_app(request)
        if not user:
            return RedirectResponse("/sign-in", status_code=302)

        async def pref(key: str, default: str) -> str:
            meta = await self.UsersMetaService.get_by_key_and_user(key, user.id)
            return meta.value if meta and meta.value else default

        return self.templates.TemplateResponse(
            request,
            name="pages/settings/profile.html",
            context={
                "request": request,
                "app": "settings",
                "app_name": "Settings",
                "menu": await self.MenuService.get_menu_component(request, app="settings"),
                "user": user,
                "current_theme": await pref("theme", "corporate"),
                "current_locale": await pref("locale", "es"),
            },
        )

    @Get("/roles", response_class=HTMLResponse)
    @Shield.need(
        name="settings.roles",
        action="read",
        type="template",
        description="view roles and permissions",
    )
    @enqueue_css(
        css_tag=str(
            Style(href="/app-static/css/app.css", type="text/css", media="all")
        ),
        position=CssSite.HEAD,
    )
    @enqueue_js(
        js_tag=(Script(src="/app-static/ts/includes/toast.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/settings/roles.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    @CSRF()
    async def roles(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="pages/settings/roles.html",
            context={
                "request": request,
                "app": "settings",
                "app_name": "Settings",
                "menu": await self.MenuService.get_menu_component(request, app="settings"),
            },
        )

    @Get("/knowledge-areas", response_class=HTMLResponse)
    @Shield.need(
        name="settings.knowledge_areas",
        action="read",
        type="template",
        description="Manage Knowledge area access by role",
    )
    @enqueue_css(
        css_tag=str(
            Style(href="/app-static/css/app.css", type="text/css", media="all")
        ),
        position=CssSite.HEAD,
    )
    @enqueue_js(
        js_tag=str(
            Script(src="/app-static/ts/includes/toast.js", type="module", defer=True)
        ),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/settings/knowledge-areas.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    @CSRF()
    async def knowledge_areas(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="pages/settings/knowledge-areas.html",
            context={
                "request": request,
                "app": "settings",
                "app_name": "Settings",
                "menu": await self.MenuService.get_menu_component(
                    request, app="settings"
                ),
            },
        )

    @Get("/users", response_class=HTMLResponse)
    @Shield.need(
        name="users.admin.read",
        action="read",
        type="template",
        description="User management (admin)",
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
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/settings/users.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    @CSRF()
    async def users(self, request: Request) -> HTMLResponse:
        return self.templates.TemplateResponse(
            request,
            name="pages/settings/users.html",
            context={
                "request": request,
                "app": "settings",
                "app_name": "Settings",
                "menu": await self.MenuService.get_menu_component(request, app="settings"),
            },
        )
