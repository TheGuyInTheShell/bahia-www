"""Service: áreas de conocimiento.

El catálogo de áreas es de administración del backend: no lo crea ni lo
edita un owner de workspace. El ``index.md`` de cada área define su
alcance y es lo que el backend compara con la propuesta de promoción.

Crear un área es una operación doble: la carpeta con su índice en Git y
la fila del catálogo. La carpeta es canónica; la fila es su índice
derivado.
"""

import hashlib
import json

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...documents.areas import is_valid_area_slug
from ...documents.constants import CATEGORY_TYPES, KNOWLEDGE_SHARED_AREA
from ..exceptions import ValidationFailedError
from .exceptions import AreaAlreadyExistsError, AreaNotFoundError
from .folders import KnowledgeAreaFolderService
from .repository import KnowledgeAreaRepository
from .schemas import (
    KnowledgeAreaBulkResult,
    KnowledgeAreaContext,
    KnowledgeAreaRead,
    KnowledgeAreaWrite,
    KnowledgeContext,
)


@Repositories(KnowledgeAreaRepository)
@Services(KnowledgeAreaFolderService)
class KnowledgeAreaService(Service):
    KnowledgeAreaRepository: KnowledgeAreaRepository
    KnowledgeAreaFolderService: KnowledgeAreaFolderService

    def _validate(self, category: str, slug: str) -> None:
        if category not in CATEGORY_TYPES:
            raise ValidationFailedError(f"Unknown knowledge category: {category}")
        self._validate_slug(slug)

    def _validate_slug(self, slug: str) -> None:
        if slug == KNOWLEDGE_SHARED_AREA:
            raise ValidationFailedError("The shared area is provisioned automatically.")
        if not is_valid_area_slug(slug):
            raise ValidationFailedError("The area slug is not valid.")

    @injectable
    @handle_service_errors
    async def list_areas(
        self,
        category: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[KnowledgeAreaRead]]:
        """Áreas activas del corpus global, opcionalmente por categoría."""
        areas = await self.KnowledgeAreaRepository.list_areas(category=category, db=db)
        return areas, None

    @injectable
    @handle_service_errors
    async def get_context(
        self,
        allowed_areas: set[tuple[str, str]] | None = None,
        access_version: str = "",
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeContext]:
        """Devuelve el catálogo visible y su versión para esta autorización."""
        records = await self.KnowledgeAreaRepository.list_areas(db=db)
        if allowed_areas is not None:
            records = [
                area
                for area in records
                if (area.category, area.slug) in allowed_areas
            ]
        areas = sorted(
            (
                KnowledgeAreaContext(
                    category=area.category,
                    slug=area.slug,
                    title=area.title,
                    description=area.description,
                )
                for area in records
            ),
            key=lambda area: (area.category, area.slug),
        )
        version_input = {
            "schema_version": 1,
            "areas": [area.model_dump(mode="json") for area in areas],
            "access_version": access_version,
        }
        canonical = json.dumps(
            version_input,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        version = f"sha256:{digest}"
        return KnowledgeContext(version=version, areas=areas), None

    @injectable
    @handle_service_errors
    async def get_area(
        self,
        area_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        area = await self.KnowledgeAreaRepository.get_area(area_id, db=db)
        if area is None:
            return None, AreaNotFoundError()
        return area, None

    @injectable
    @handle_service_errors
    async def get_area_by_slug(
        self,
        category: str,
        slug: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        area = await self.KnowledgeAreaRepository.get_area_by_slug(
            category, slug, db=db
        )
        if area is None:
            return None, AreaNotFoundError()
        return area, None

    @injectable
    @handle_service_errors
    async def create_area(
        self,
        payload: KnowledgeAreaWrite,
        user_id: int = 0,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        """Crea la carpeta y su fila de catálogo."""
        category = payload.category.strip()
        slug = payload.slug.strip().lower()
        self._validate(category, slug)

        existing = await self.KnowledgeAreaRepository.get_area_by_slug(
            category, slug, db=db
        )
        if existing is not None:
            return None, AreaAlreadyExistsError()

        folder, error = await self.KnowledgeAreaFolderService.create_area_folder(
            category=category,
            slug=slug,
            title=payload.title,
            description=payload.description,
            user_id=user_id,
            db=db,
        )
        if error:
            return None, error
        assert folder is not None
        index_path, title, description = folder

        area = await self.KnowledgeAreaRepository.create_area(
            category=category,
            slug=slug,
            title=title,
            description=description,
            index_path=index_path,
            db=db,
        )
        return area, None

    @injectable
    @handle_service_errors
    async def create_area_in_all_categories(
        self,
        payload: KnowledgeAreaWrite,
        user_id: int = 0,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeAreaBulkResult]:
        """Crea el área en todas las categorías, omitiendo las que ya la tienen."""
        slug = payload.slug.strip().lower()
        self._validate_slug(slug)

        result = KnowledgeAreaBulkResult()
        for category in CATEGORY_TYPES:
            area, error = await self.create_area(
                payload.model_copy(update={"category": category, "slug": slug}),
                user_id=user_id,
                db=db,
            )
            if area is not None:
                result.created.append(area)
            elif isinstance(error, AreaAlreadyExistsError):
                result.skipped.append(category)
            else:
                result.failed[category] = error.message if error else "unknown"
        return result, None

    @injectable
    @handle_service_errors
    async def update_area(
        self,
        area_id: int,
        payload: KnowledgeAreaWrite,
        user_id: int = 0,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeAreaRead]:
        """Actualiza el título, descripción e índice de un área existente."""
        area = await self.KnowledgeAreaRepository.get_area(area_id, db=db)
        if area is None:
            return None, AreaNotFoundError()

        _, error = await self.KnowledgeAreaFolderService.update_area_folder(
            category=area.category,
            slug=area.slug,
            title=payload.title,
            description=payload.description,
            user_id=user_id,
            db=db,
        )
        if error:
            return None, error

        updated = await self.KnowledgeAreaRepository.update_area(
            area_id,
            {"title": payload.title, "description": payload.description},
            db=db,
        )
        if updated is None:
            return None, AreaNotFoundError()
        return updated, None
