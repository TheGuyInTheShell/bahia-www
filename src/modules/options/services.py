from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.register.service import Service
from core.lib.decorators.repositories import Repositories
from .repository import OptionsRepository
from .schemas import Option
from fastapi import Depends
from core.database import get_async_db
from core.lib.decorators.injectable import injectable


@Repositories(OptionsRepository)
class OptionsService(Service):
    OptionsRepository: OptionsRepository

    @injectable
    async def create_options(
        self,
        name: str,
        context: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Option:
        """
        Create a new options in the database.
        """
        return await self.OptionsRepository.create(name, context, value)

    @injectable
    async def get_option(
        self,
        context: str,
        name: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[Option]:
        """
        Query an option in the database.
        """
        return await self.OptionsRepository.get_option(context, name, value)

    @injectable
    async def get_by_context_and_name(
        self,
        context: str,
        name: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[Option]:
        return await self.OptionsRepository.get_by_context_and_name(context, name)

    @injectable
    async def list_options(
        self,
        context: Optional[str] = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[Option]:
        return await self.OptionsRepository.list_options(context)

    @injectable
    async def update_option(
        self,
        option_id: int | str,
        name: str,
        context: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[Option]:
        return await self.OptionsRepository.update_option(option_id, name, context, value)
