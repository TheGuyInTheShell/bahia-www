"""
Template controller para /dashboard.

El dashboard fue reemplazado por el selector de apps (/home). Esta ruta
queda como alias de compatibilidad para bookmarks y redirects antiguos.
"""

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from core.lib.decorators import Get
from core.lib.register import Template
from core.security.shield import Shield


@Shield.register(context="Dashboard")
class Dashboard(Template):
    """Alias de compatibilidad: /dashboard → /home (selector de apps)."""

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name="dashboard",
        action="read",
        type="template",
        description="Permite acceder al dashboard.",
    )
    async def dashboard_index(self, request: Request) -> RedirectResponse:
        """Redirige al selector de apps."""
        return RedirectResponse("/home", status_code=302)
