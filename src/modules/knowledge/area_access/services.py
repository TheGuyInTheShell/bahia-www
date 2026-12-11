import hashlib
import json

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from ..exceptions import ValidationFailedError
from .repository import RoleKnowledgeAreaRepository
from .schemas import RoleKnowledgeAreas


@Repositories(RoleKnowledgeAreaRepository)
class RoleKnowledgeAreaService(Service):
    RoleKnowledgeAreaRepository: RoleKnowledgeAreaRepository

    @injectable
    @handle_service_errors
    async def get_role_areas(
        self, role_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[RoleKnowledgeAreas]:
        areas = await self.RoleKnowledgeAreaRepository.list_areas(db=db)
        assigned = await self.RoleKnowledgeAreaRepository.list_role_area_ids(
            role_id, db=db
        )
        return RoleKnowledgeAreas(
            role_id=role_id, areas=areas, assigned_area_ids=assigned
        ), None

    @injectable
    @handle_service_errors
    async def list_allowed_area_keys(
        self, role_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[set[tuple[str, str]]]:
        return await self.RoleKnowledgeAreaRepository.list_allowed_area_keys(
            role_id, db=db
        ), None

    @injectable
    @handle_service_errors
    async def get_access_version(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[str]:
        assignments = await self.RoleKnowledgeAreaRepository.list_assignments(db=db)
        serialized = json.dumps(assignments, separators=(",", ":"))
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        return f"sha256:{digest}", None

    @injectable
    @handle_service_errors
    async def replace_role_areas(
        self,
        role_id: int,
        area_ids: list[int],
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[RoleKnowledgeAreas]:
        areas = await self.RoleKnowledgeAreaRepository.replace_role_areas(
            role_id, area_ids, db=db
        )
        if areas is None:
            return None, ValidationFailedError(
                "One or more Knowledge areas are invalid or inactive."
            )
        available = await self.RoleKnowledgeAreaRepository.list_areas(db=db)
        assigned = [area.id for area in areas]
        return RoleKnowledgeAreas(
            role_id=role_id, areas=available, assigned_area_ids=assigned
        ), None
