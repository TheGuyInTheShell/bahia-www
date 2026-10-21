"""Controller API: Knowledge.

Catálogo de áreas, referencias del corpus global y su estado de índice. El
contenido canónico vive en el repositorio Git de Knowledge; aquí solo hay
referencias y procedencia.
"""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.shield import Shield

from src.api.utils.auth import correlation_id, current_user_id
from src.api.utils.errors import api_error
from src.modules.knowledge.area.services import KnowledgeAreaService
from src.modules.knowledge.document.services import KnowledgeDocumentService
from src.modules.users.services import UsersService


@Shield.register(context="Knowledge API")
@Services(UsersService, KnowledgeAreaService, KnowledgeDocumentService)
class KnowledgeController(Controller):
    UsersService: UsersService
    KnowledgeAreaService: KnowledgeAreaService
    KnowledgeDocumentService: KnowledgeDocumentService

    @Get("/areas")
    @Shield.need(
        name="knowledge.areas.read",
        action="read",
        type="endpoint",
        description="Lista las áreas de conocimiento con su alcance.",
    )
    async def list_areas(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ):
        await current_user_id(request, self.UsersService, db)
        result, error = await self.KnowledgeAreaService.list_areas(db=db)
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/areas/{slug}")
    @Shield.need(
        name="knowledge.areas.read",
        action="read",
        type="endpoint",
        description="Detalle de un área de conocimiento.",
    )
    async def get_area(
        self,
        request: Request,
        slug: str,
        db: AsyncSession = Depends(get_async_db),
    ):
        await current_user_id(request, self.UsersService, db)
        result, error = await self.KnowledgeAreaService.get_area_by_slug(slug, db=db)
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/documents")
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Lista las referencias del corpus global.",
    )
    async def list_documents(
        self,
        request: Request,
        area_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ):
        await current_user_id(request, self.UsersService, db)
        result, error = await self.KnowledgeDocumentService.list_documents(
            area_id=area_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/documents/{document_id}")
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Referencia de un documento global con su procedencia.",
    )
    async def get_document(
        self,
        request: Request,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        await current_user_id(request, self.UsersService, db)
        result, error = await self.KnowledgeDocumentService.get_document(
            document_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
