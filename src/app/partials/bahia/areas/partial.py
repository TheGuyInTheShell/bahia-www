"""Fragmento HTMX con el listado de áreas de Knowledge."""

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from fastcore.xml import Li, Span, Ul, to_xml
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Partial
from core.security.shield import Shield

from src.modules.knowledge.area.services import KnowledgeAreaService


@Services(KnowledgeAreaService)
@Shield.register(context="Bahia WEB")
class BahiaAreasPartial(Partial):
    """Lista de áreas para refrescar la página sin recargarla."""

    KnowledgeAreaService: KnowledgeAreaService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name="bahia.areas",
        action="read",
        type="ui",
        description="Listado de áreas de Knowledge.",
    )
    async def list_areas(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ) -> HTMLResponse:
        areas, _ = await self.KnowledgeAreaService.list_areas(db=db)
        items = [
            Li(
                Span(
                    f"{area.category}/{area.slug}",
                    cls="font-mono text-xs",
                ),
                Span(area.title, cls="text-sm"),
                Span(area.index_path, cls="text-xs text-base-content/50"),
                cls="py-2 flex items-center gap-3",
            )
            for area in (areas or [])
        ]
        return HTMLResponse(content=to_xml(Ul(*items, cls="divide-y divide-base-200")))
