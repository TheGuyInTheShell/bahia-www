from typing import List, Union
from fastapi import Depends
from core.lib.decorators.injectable import injectable
from core.database import get_async_db
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.register.service import Service
from core.lib.decorators.repositories import Repositories

from .repository import UsersMetaRepository
from .schemas import MetaUsersRead


@Repositories(UsersMetaRepository)
class UsersMetaService(Service):
    UsersMetaRepository: UsersMetaRepository

    @injectable
    async def get_by_key_and_user(
        self,
        key: str,
        ref_user: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead | None:
        return await self.UsersMetaRepository.get_by_key_and_user(key, ref_user)

    @injectable
    async def list_by_key(
        self,
        key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> List[MetaUsersRead]:
        return await self.UsersMetaRepository.list_by_key(key)

    @injectable
    async def upsert_value(
        self,
        key: str,
        value: str,
        ref_user: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead:
        return await self.UsersMetaRepository.upsert_value(key, value, ref_user)

    @injectable
    async def create_meta_users(
        self,
        key: str,
        value: str,
        ref_user: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead:
        """
        Create a new meta in the database.
        """
        return await self.UsersMetaRepository.create_meta_users(
            key=key, value=value, ref_user_id=ref_user
        )

    @injectable
    async def get_meta_users(
        self,
        id: Union[int, str],
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead:
        """
        Get a meta by ID from the database.
        """
        meta_obj = await self.UsersMetaRepository.get_meta_users(id)
        if not meta_obj:
            raise Exception(f"MetaUsers not found for id {id}")
        return meta_obj

    @injectable
    async def get_meta_users_all(
        self,
        page: int = 1,
        order: str = "asc",
        status: str = "exists",
        db: AsyncSession = Depends(get_async_db),
    ) -> List[MetaUsersRead]:
        """
        Get all metas from the database.
        """
        return await self.UsersMetaRepository.get_meta_users_all(page, order, status)

    @injectable
    async def delete_meta_users(
        self,
        id: Union[int, str],
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        """
        Delete a meta from the database.
        """
        await self.UsersMetaRepository.delete_meta_users(id)

    @injectable
    async def update_meta_users(
        self,
        id: Union[int, str],
        key: str,
        value: str,
        ref_user: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead:
        """
        Update a meta in the database.
        """
        meta_obj = await self.UsersMetaRepository.update_meta_users(id, key, value, ref_user)
        if not meta_obj:
            raise Exception(f"MetaUsers not found for id {id}")
        return meta_obj