"""Service: áreas de conocimiento.

El catálogo de áreas es de administración del backend: no lo crea ni lo
edita un owner de workspace. El ``index.md`` de cada área define su
alcance y es lo que el backend compara con la propuesta de promoción.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_knowledge_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from .exceptions import AreaAlreadyExistsError, AreaNotFoundError
from .repository import KnowledgeAreaRepository
from .schemas import KnowledgeAreaRead, KnowledgeAreaWrite


@Repositories(KnowledgeAreaRepository)
class KnowledgeAreaService(Service):
    KnowledgeAreaRepository: KnowledgeAreaRepository

    @injectable
    @handle_service_errors
    async def list_areas(
        self,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[list[KnowledgeAreaRead]]:
        """Áreas activas del corpus global."""
        areas = await self.KnowledgeAreaRepository.list_areas(db=db)
        return areas, None

    @injectable
    @handle_service_errors
    async def get_area(
        self,
        area_id: int,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        area = await self.KnowledgeAreaRepository.get_area(area_id, db=db)
        if area is None:
            return None, AreaNotFoundError()
        return area, None

    @injectable
    @handle_service_errors
    async def get_area_by_slug(
        self,
        slug: str,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        area = await self.KnowledgeAreaRepository.get_area_by_slug(slug, db=db)
        if area is None:
            return None, AreaNotFoundError()
        return area, None

    @injectable
    @handle_service_errors
    async def create_area(
        self,
        payload: KnowledgeAreaWrite,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        """Crea un área. Reserved a la administración del backend."""
        existing = await self.KnowledgeAreaRepository.get_area_by_slug(
            payload.slug, db=db
        )
        if existing is not None:
            return None, AreaAlreadyExistsError()
        area = await self.KnowledgeAreaRepository.create_area(
            slug=payload.slug,
            title=payload.title,
            description=payload.description,
            index_path=payload.index_path,
            db=db,
        )
        return area, None

    @injectable
    @handle_service_errors
    async def update_area(
        self,
        area_id: int,
        payload: KnowledgeAreaWrite,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        """Actualiza un área. Reserved a la administración del backend."""
        area = await self.KnowledgeAreaRepository.update_area(
            area_id, payload.model_dump(exclude_none=True), db=db
        )
        if area is None:
            return None, AreaNotFoundError()
        return area, None
