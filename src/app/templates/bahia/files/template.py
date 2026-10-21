"""Explorador de archivos de la app bahía.

Muestra los documentos Markdown del corpus: de un workspace o del global de
Knowledge. Es de **solo lectura**: ofrece la vista previa, el historial de
revisiones y el diff, pero no permite escribir ni borrar.
"""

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
class BahiaFilesTemplate(Template):
    """Explorador del corpus canónico."""

    BahiaObservabilityService: BahiaObservabilityService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Documentos del corpus de un workspace o del global.",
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
    async def bahia_files(self, request: Request) -> HTMLResponse:
        """Listado de documentos y, si se pide, la vista de uno."""
        params = request.query_params
        workspace_id = params.get("workspace_id")
        scope_workspace = int(workspace_id) if workspace_id else None
        selected_path = params.get("path") or ""

        tree, _ = await self.BahiaObservabilityService.list_files(
            workspace_id=scope_workspace
        )
        workspaces, _ = await self.BahiaObservabilityService.list_workspaces(limit=100)

        content = None
        history = None
        if selected_path:
            content, _ = await self.BahiaObservabilityService.read_file(
                workspace_id=scope_workspace, path=selected_path
            )
            history, _ = await self.BahiaObservabilityService.file_history(
                workspace_id=scope_workspace, path=selected_path
            )

        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/files.html",
            context={
                "request": request,
                "nav_active": "bahia.files",
                "tree": tree,
                "entries": tree.entries if tree else [],
                "workspaces": workspaces.items if workspaces else [],
                "selected_workspace": scope_workspace,
                "selected_path": selected_path,
                "content": content,
                "history": history,
            },
        )
