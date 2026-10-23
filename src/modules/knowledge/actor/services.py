"""Reglas de aplicación para el perfil global de Actor de Knowledge."""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from .exceptions import KnowledgeActorNotFoundError
from .repository import KnowledgeActorRepository
from .schemas import KnowledgeActorRead, KnowledgeActorWrite


@Repositories(KnowledgeActorRepository)
class KnowledgeActorService(Service):
    KnowledgeActorRepository: KnowledgeActorRepository

    @injectable
    @handle_service_errors
    async def get_actor_profile(
        self,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeActorRead]:
        actor = await self.KnowledgeActorRepository.get_by_user_id(user_id, db=db)
        if actor is None:
            return None, KnowledgeActorNotFoundError()
        return actor, None

    @injectable
    @handle_service_errors
    async def upsert_actor_profile(
        self,
        user_id: int,
        payload: KnowledgeActorWrite,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[KnowledgeActorRead]:
        actor = await self.KnowledgeActorRepository.upsert_actor_profile(
            user_id=user_id,
            title=payload.title,
            knowledge_description=payload.knowledge_description,
            db=db,
        )
        return actor, None
