from fastapi import Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.decorators.injectable import injectable

from core.database import get_async_db
from core.lib.register.repository import Repository

from ..users.models import User as UserModel
from ..roles.models import Role
from .schemas import CreateUser, INUser, User as UserSchema


class AuthRepository(Repository):
    @injectable
    async def get_by_id(
        self,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> INUser | None:
        result = await db.execute(select(UserModel).where(UserModel.id == user_id))
        user = result.scalar_one_or_none()
        return self._to_schema(user) if user else None

    @injectable
    async def get_by_username(
        self,
        username: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> INUser | None:
        result = await UserModel.find_by_colunm(db, "username", username)
        user = result.scalar_one_or_none()
        return self._to_schema(user) if user else None

    @injectable
    async def _get_owner_role_id(
        self,
        db: AsyncSession = Depends(get_async_db),
    ) -> int:
        result = await db.execute(
            select(Role).where((func.lower(Role.name) == "owner") | (Role.level == 1))
        )
        owner_role = result.scalar_one_or_none()
        if not owner_role:
            owner_role = Role(name="owner", description="Owner", level=1, disabled=False)
            db.add(owner_role)
            await db.flush()
        return owner_role.id

    @injectable
    async def create_owner_user(
        self,
        username: str,
        password_hash: str,
        email: str,
        full_name: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> UserSchema:
        owner_role_id = await self._get_owner_role_id()
        user = await UserModel(
            username=username,
            password=password_hash,
            email=email,
            full_name=full_name,
            role_ref=owner_role_id,
        ).save(db)
        return self._to_schema(user)

    def _to_schema(self, user) -> INUser:
        return INUser(
            uid=user.uid,
            id=user.id,
            username=user.username,
            email=user.email,
            full_name=user.full_name,
            role=user.role_ref,
            otp_enabled=user.otp_enabled,
            password=user.password,
        )
