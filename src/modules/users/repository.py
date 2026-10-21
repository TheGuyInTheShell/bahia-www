from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone
from typing import Sequence

from core.lib.decorators.injectable import injectable

from core.database import get_async_db
from core.lib.register.repository import Repository

from .models import User as UserModel
from .schemas import User as UserSchema


class UsersRepository(Repository):
    @injectable
    async def get_by_username(
        self,
        username: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> UserSchema | None:
        query = await UserModel.find_by_colunm(db, "username", username)
        user = query.scalar_one_or_none()
        return self._to_schema(user) if user else None

    @injectable
    async def get_by_id(
        self,
        user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> UserSchema | None:
        query = await UserModel.find_by_colunm(db, "id", user_id)
        user = query.scalar_one_or_none()
        return self._to_schema(user) if user else None

    @injectable
    async def update(
        self,
        user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
        **fields,
    ) -> UserSchema | None:
        user = await UserModel.find_one(db, user_id)
        if not user:
            return None
        for k, v in fields.items():
            if v is not None:
                setattr(user, k, v)
        await user.save(db)
        return self._to_schema(user)

    @injectable
    async def update_password(
        self,
        user_id: int | str,
        password_hash: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> UserSchema:
        user = await UserModel.find_one(db, user_id)
        user.password = password_hash
        await user.save(db)
        return self._to_schema(user)

    @injectable
    async def set_otp_secret(
        self,
        user_id: int | str,
        secret: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user = await UserModel.find_one(db, user_id)
        user.otp_secret = secret
        await user.save(db)

    @injectable
    async def get_otp_secret(
        self,
        user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> str | None:
        user = await UserModel.find_one(db, user_id)
        return user.otp_secret if user else None

    @injectable
    async def set_otp_enabled(
        self,
        user_id: int | str,
        enabled: bool,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user = await UserModel.find_one(db, user_id)
        user.otp_enabled = enabled
        await user.save(db)

    @injectable
    async def create_owner_user(
        self,
        username: str,
        password_hash: str,
        email: str,
        full_name: str,
        role_ref: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> UserSchema:
        new_user = UserModel(
            username=username,
            password=password_hash,
            email=email,
            full_name=full_name,
            role_ref=role_ref,
        )
        await new_user.save(db)
        return self._to_schema(new_user)

    @injectable
    async def get_by_ids(
        self,
        user_ids: Sequence[int],
        db: AsyncSession = Depends(get_async_db),
    ) -> list[UserSchema]:
        """Usuarios por su identificador, en una sola consulta."""
        if not user_ids:
            return []
        query = select(UserModel).where(
            UserModel.id.in_(list(user_ids)),
            UserModel.deleted_at.is_(None),
        )
        rows = (await db.execute(query)).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def list_users(
        self,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> tuple[list[UserSchema], int]:
        from sqlalchemy import func, or_

        query = select(UserModel).where(UserModel.deleted_at.is_(None))
        count_query = select(func.count(UserModel.id)).where(UserModel.deleted_at.is_(None))

        if search:
            term = f"%{search}%"
            cond = or_(
                UserModel.username.ilike(term),
                UserModel.email.ilike(term),
                UserModel.full_name.ilike(term),
            )
            query = query.where(cond)
            count_query = count_query.where(cond)

        total = (await db.execute(count_query)).scalar_one()
        query = query.order_by(UserModel.created_at.desc())
        query = query.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(query)
        rows = result.scalars().all()
        return [self._to_schema(r) for r in rows], total

    @injectable
    async def create_user(
        self,
        username: str,
        email: str,
        full_name: str,
        password_hash: str,
        role_ref: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> UserSchema:
        user = UserModel(
            username=username, email=email, full_name=full_name,
            password=password_hash, role_ref=role_ref,
            must_change_password=False,
        )
        await user.save(db)
        return self._to_schema(user)

    @injectable
    async def deactivate(
        self,
        user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user = await UserModel.find_one(db, user_id)
        if user:
            user.deleted_at = datetime.now(timezone.utc)
            await user.save(db)

    @injectable
    async def reactivate(
        self,
        user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user = await UserModel.find_one(db, user_id)
        if user:
            setattr(user, "deleted_at", None)
            await user.save(db)

    @injectable
    async def set_must_change_password(
        self,
        user_id: int | str,
        must_change: bool,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user = await UserModel.find_one(db, user_id)
        if user:
            user.must_change_password = must_change
            await user.save(db)

    def _to_schema(self, user) -> UserSchema:
        return UserSchema(
            id=user.id,
            username=user.username,
            full_name=user.full_name,
            email=user.email,
            role=user.role_ref,
            otp_enabled=user.otp_enabled,
            created_at=user.created_at,
        )