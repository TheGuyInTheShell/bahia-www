"""UI de áreas de Knowledge.

Listar, crear y editar áreas. La carpeta y su ``index.md`` son canónicos:
crear un área exige el índice, y editar solo cambia título y descripción.
No existe acción de borrado.
"""

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get, Post
from core.lib.decorators.services import Services
from core.lib.register import Template
from core.security.shield import Shield
from core.services.ui.enqueue_js import Script, Site, enqueue_js

from src.app.context.page_assets import page_assets
from src.domain.services.menu import MenuService
from src.modules.documents.constants import CATEGORY_TYPES
from src.modules.knowledge.area.schemas import KnowledgeAreaWrite
from src.modules.knowledge.area.services import KnowledgeAreaService

from ..template import BAHIA_PERMISSION, bahia_menu


@Services(MenuService, KnowledgeAreaService)
@Shield.register(context="Bahia WEB")
class BahiaAreasTemplate(Template):
    """Catálogo de áreas de Knowledge y su ``index.md``."""

    MenuService: MenuService
    KnowledgeAreaService: KnowledgeAreaService

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name=BAHIA_PERMISSION,
        action="read",
        type="template",
        description="Lista las áreas de Knowledge y su índice.",
    )
    @page_assets
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/bahia-areas.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    async def index(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ) -> HTMLResponse:
        return await self._render(request, db)

    @Post("/", response_class=HTMLResponse)
    @Shield.need(
        name="bahia.areas.create",
        action="write",
        type="template",
        description="Crea un área con su carpeta e index.md.",
    )
    @page_assets
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/bahia-areas.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    async def create(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ) -> HTMLResponse:
        form = await request.form()
        all_categories = str(form.get("all_categories", "")) == "1"
        payload = KnowledgeAreaWrite(
            category=str(form.get("category", "")).strip()
            or next(iter(CATEGORY_TYPES)),
            slug=str(form.get("slug", "")).strip().lower(),
            title=str(form.get("title", "")).strip(),
            description=str(form.get("description", "")).strip(),
        )
        if all_categories:
            result, error = (
                await self.KnowledgeAreaService.create_area_in_all_categories(
                    payload, user_id=0, db=db
                )
            )
            if error:
                return await self._render(
                    request,
                    db,
                    status_code=409,
                    error_message=error.message,
                    form=payload,
                )
            message_parts = []
            if result.created:
                message_parts.append(
                    "Áreas registradas: "
                    + ", ".join(area.category for area in result.created)
                )
            if result.skipped:
                message_parts.append("Ya existían: " + ", ".join(result.skipped))
            if not result.created and not result.skipped and not result.failed:
                message_parts.append("No se creó ninguna área.")
            error_message = ""
            if result.failed:
                error_message = "No se pudieron crear: " + "; ".join(
                    f"{category} ({message})"
                    for category, message in result.failed.items()
                )
            if not result.created and not error_message:
                message_parts = ["El área ya existía en todas las categorías."]
            return await self._render(
                request,
                db,
                status_code=201
                if result.created
                else (409 if error_message else 200),
                message=" · ".join(message_parts),
                error_message=error_message,
                form=None if result.created else payload,
            )

        area, error = await self.KnowledgeAreaService.create_area(
            payload, user_id=0, db=db
        )
        if error:
            return await self._render(
                request,
                db,
                status_code=409,
                error_message=f"{error.message} ({payload.category}/{payload.slug}/index.md)",
                form=payload,
            )
        return await self._render(
            request,
            db,
            status_code=201,
            message=f"Area creada: {area.index_path}",
        )

    @Post("/{area_id}", response_class=HTMLResponse)
    @Shield.need(
        name="bahia.areas.update",
        action="update",
        type="template",
        description="Actualiza el título, la descripción y el index.md de un área.",
    )
    @page_assets
    @enqueue_js(
        js_tag=str(
            Script(
                src="/app-static/ts/pages/bahia-areas.js",
                type="module",
                defer=True,
            )
        ),
        position=Site.BODY_AFTER,
    )
    async def update(
        self,
        request: Request,
        area_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> HTMLResponse:
        form = await request.form()
        payload = KnowledgeAreaWrite(
            category=str(form.get("category", "")).strip(),
            slug=str(form.get("slug", "")).strip().lower(),
            title=str(form.get("title", "")).strip(),
            description=str(form.get("description", "")).strip(),
        )
        area, error = await self.KnowledgeAreaService.update_area(
            area_id, payload, user_id=0, db=db
        )
        if error:
            return await self._render(
                request,
                db,
                status_code=409,
                error_message=error.message,
                form=payload,
            )
        return await self._render(
            request,
            db,
            message=f"Area actualizada: {area.index_path}",
        )

    async def _render(
        self,
        request: Request,
        db: AsyncSession,
        status_code: int = 200,
        message: str = "",
        error_message: str = "",
        form=None,
    ) -> HTMLResponse:
        areas, _ = await self.KnowledgeAreaService.list_areas(db=db)
        return self.templates.TemplateResponse(
            request,
            name="pages/bahia/areas.html",
            context={
                "request": request,
                "menu": await bahia_menu(request, self.MenuService),
                "areas": areas or [],
                "message": message,
                "error_message": error_message,
                "form": form,
            },
            status_code=status_code,
        )
