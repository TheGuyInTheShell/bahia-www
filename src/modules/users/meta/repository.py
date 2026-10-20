from typing import List, Union
from fastapi import Depends
from core.lib.decorators.injectable import injectable
from core.database import get_async_db
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.register.repository import Repository

from .models import MetaUsers


from typing import List, Union
from fastapi import Depends
from core.lib.decorators.injectable import injectable
from core.database import get_async_db
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.register.repository import Repository

from .models import MetaUsers
from .schemas import MetaUsersRead


def _to_read(row: MetaUsers) -> MetaUsersRead:
    """Convierte DENTRO de la sesión viva — nunca escapar ORM (regla #4)."""
    return MetaUsersRead.model_validate(row)


class UsersMetaRepository(Repository):
    @injectable
    async def get_by_key_and_user(
        self,
        key: str,
        ref_user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead | None:
        query = select(MetaUsers).where(
            MetaUsers.key == key,
            MetaUsers.ref_user == ref_user_id,
        )
        result = await db.execute(query)
        row = result.scalar_one_or_none()
        return _to_read(row) if row else None

    @injectable
    async def list_by_key(
        self,
        key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> List[MetaUsersRead]:
        query = select(MetaUsers).where(MetaUsers.key == key)
        result = await db.execute(query)
        return [_to_read(row) for row in result.scalars().all()]

    @injectable
    async def upsert_value(
        self,
        key: str,
        value: str,
        ref_user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead:
        """Inserta o actualiza y CONSOLIDA (commit) — durabilidad inmediata."""
        query = select(MetaUsers).where(
            MetaUsers.key == key,
            MetaUsers.ref_user == ref_user_id,
        )
        result = await db.execute(query)
        meta = result.scalar_one_or_none()

        if meta:
            meta.value = value
            await meta.save(db)          # update + commit
        else:
            meta = MetaUsers(key=key, value=value, ref_user=ref_user_id)
            await meta.save(db)          # insert + commit
        return _to_read(meta)

    @injectable
    async def create_meta_users(
        self,
        key: str,
        value: str,
        ref_user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead:
        meta_obj = MetaUsers(key=key, value=value, ref_user=ref_user_id)
        await meta_obj.save(db)
        return _to_read(meta_obj)

    @injectable
    async def get_meta_users(
        self,
        id: Union[int, str],
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead | None:
        row = await MetaUsers.find_one(db, id)
        return _to_read(row) if row else None

    @injectable
    async def get_meta_users_all(
        self,
        page: int = 1,
        order: str = "asc",
        status: str = "exists",
        db: AsyncSession = Depends(get_async_db),
    ) -> List[MetaUsersRead]:
        rows = await MetaUsers.find_some(db, page, order, status)
        return [_to_read(r) for r in rows]

    @injectable
    async def delete_meta_users(
        self,
        id: Union[int, str],
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        await MetaUsers.delete(db, id)

    @injectable
    async def update_meta_users(
        self,
        id: Union[int, str],
        key: str,
        value: str,
        ref_user: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaUsersRead | None:
        meta_obj = await MetaUsers.find_one(db, id)
        if not meta_obj:
            return None
        meta_obj.key = key
        meta_obj.value = value
        meta_obj.ref_user = ref_user
        await meta_obj.save(db)
        return _to_read(meta_obj)