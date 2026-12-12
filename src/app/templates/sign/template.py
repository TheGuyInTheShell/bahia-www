"""
Template controller para la raíz de app (/).

Este módulo define las rutas de la página principal de la aplicación pública.
"""

from fastapi import Request
from fastapi.responses import HTMLResponse

from core.lib.decorators import Get
from core.lib.register import Template
from core.services.ui.enqueue_js import enqueue_js, Site, Script
from core.services.ui.enqueue_css import enqueue_css, CssSite, Style
from core.security.csrf.csrf import CSRF
from src.modules.auth.shields import SignInShield
from core.security.shield import Shield
from core.security.guards import guard
from src.app.partials.sign.continuation import safe_local_continuation


class SignTemplate(Template):
    """Controlador de templates para la raíz de la aplicación pública."""

    # OAuth continuation contains nested URLs; validate its local destination instead.
    @guard.suspicious_detection(enabled=False)
    @Get("/in", response_class=HTMLResponse)
    @Shield.basic(resolver=SignInShield())
    @CSRF(["form"])
    @enqueue_css(
        css_tag=(
            Style(href="/app-static/css/app.css", type="text/css", media="all")
        ),
        position=CssSite.HEAD,
    )
    @enqueue_js(
        js_tag=Script(src="/app-static/ts/icons.js", type="module", defer=True),
        position=Site.HEAD,
    )
    @enqueue_js(
        js_tag=Script(
            src="/app-static/ts/pages/sign/in.js",
            type="module",
            defer=True,
        ),
        position=Site.BODY_AFTER,
    )
    async def sign_in(self, request: Request) -> HTMLResponse:
        """Renderiza la página de sign in de la aplicación.

        Args:
            request: Objeto Request de FastAPI.

        Returns:
            Respuesta HTML con la página principal renderizada.
        """

        return self.templates.TemplateResponse(
            request,
            name="pages/sign/in.html",
            context={
                "request": request,
                "next_url": safe_local_continuation(request.query_params.get("next")),
            },
        )
