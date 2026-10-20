from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.register.service import Service
from core.lib.decorators.exceptions import handle_service_errors, ServiceResult

from core.lib.decorators.injectable import injectable
from core.database import get_async_db

from ..permissions.models import Permission
from .models import Role
from .schemas import RQRole, RSRole, RQUpdateRole, RSRoleWithStatsListPaginated
from ..role_permissions.models import RolePermission


class RolesService(Service):
    @handle_service_errors
    @injectable
    async def create_role(
        self, rq_role: RQRole, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[RSRole]:
        role = await Role(**rq_role.model_dump()).save(db)

        return (
            RSRole(
                id=role.id,
                uid=role.uid,
                name=role.name,
                description=role.description,
                level=role.level,
            ),
            None,
        )

    @handle_service_errors
    @injectable
    async def get_role_by_name(
        self, name: str, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[RSRole]:
        result = await Role.find_by_colunm(db, "name", name)
        role = result.scalar_one_or_none()
        if not role:
            return None, None
        return (
            RSRole(
                id=role.id,
                uid=role.uid,
                name=role.name,
                description=role.description,
                level=role.level,
            ),
            None,
        )

    @handle_service_errors
    @injectable
    async def get_role_by_id(
        self,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[RSRole]:
        role = await Role.find_one(db, role_id)
        if not role:
            return None, None
        return (
            RSRole(
                id=role.id,
                uid=role.uid,
                name=role.name,
                description=role.description,
                level=role.level,
                disabled=role.disabled,
            ),
            None,
        )

    @handle_service_errors
    @injectable
    async def get_all_roles(
        self,
        db: AsyncSession = Depends(get_async_db),
        page: int = 1,
        page_size: int = 20,
        search: str = "",
    ) -> ServiceResult[RSRoleWithStatsListPaginated]:
        """
        Lista paginada de roles con conteo de permisos y usuarios.
        """
        from sqlalchemy.future import select
        from sqlalchemy import func
        from ..role_permissions.models import RolePermission
        from ..users.models import User as UserModel
        from .schemas import RSRoleWithStats, RSRoleWithStatsListPaginated

        # Subquery: permissions_count per role
        perms_sq = (
            select(RolePermission.role_id, func.count(RolePermission.permission_id).label("permissions_count"))
            .group_by(RolePermission.role_id)
            .subquery()
        )
        # Subquery: users_count per role
        users_sq = (
            select(UserModel.role_ref, func.count(UserModel.id).label("users_count"))
            .group_by(UserModel.role_ref)
            .subquery()
        )

        query = (
            select(
                Role,
                func.coalesce(perms_sq.c.permissions_count, 0).label("permissions_count"),
                func.coalesce(users_sq.c.users_count, 0).label("users_count"),
            )
            .outerjoin(perms_sq, Role.id == perms_sq.c.role_id)
            .outerjoin(users_sq, Role.id == users_sq.c.role_ref)
        )

        if search:
            query = query.where(Role.name.ilike(f"%{search}%"))

        # Count total
        count_q = select(func.count()).select_from(query.subquery())
        total_result = await db.execute(count_q)
        total = total_result.scalar_one()

        # Paginate
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size).order_by(Role.level)
        result = await db.execute(query)
        rows = result.all()

        total_pages = max(1, (total + page_size - 1) // page_size)
        data = [
            RSRoleWithStats(
                id=row.Role.id,
                uid=row.Role.uid,
                name=row.Role.name,
                description=row.Role.description,
                level=row.Role.level,
                disabled=row.Role.disabled,
                permissions_count=row.permissions_count,
                users_count=row.users_count,
            )
            for row in rows
        ]

        return (
            RSRoleWithStatsListPaginated(
                data=data,
                total=total,
                page=page,
                page_size=page_size,
                total_pages=total_pages,
                has_next=page < total_pages,
                has_prev=page > 1,
            ),
            None,
        )

    @handle_service_errors
    @injectable
    async def update_role(
        self,
        role_id: int,
        payload: RQUpdateRole,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[RSRole]:
        """
        Actualiza un rol existente.
        """
        role = await Role.find_one(db, role_id)
        if not role:
            from core.lib.decorators.exceptions import BaseError
            class RoleNotFoundError(BaseError):
                message = "Role not found"
                status_code = 404
            return None, RoleNotFoundError()

        if payload.name is not None:
            role.name = payload.name
        if payload.description is not None:
            role.description = payload.description
        if payload.level is not None:
            role.level = payload.level
        if payload.disabled is not None:
            role.disabled = payload.disabled

        await db.commit()
        await db.refresh(role)

        return (
            RSRole(
                id=role.id,
                uid=role.uid,
                name=role.name,
                description=role.description,
                level=role.level,
            ),
            None,
        )

    @handle_service_errors
    @injectable
    async def delete_role(
        self,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        """
        Soft-delete de un rol.
        """
        role = await Role.find_one(db, role_id)
        if not role:
            from core.lib.decorators.exceptions import BaseError
            class RoleNotFoundError(BaseError):
                message = "Role not found"
                status_code = 404
            return None, RoleNotFoundError()

        await Role.delete(db, role.id)
        await db.commit()
        return None, None

    @handle_service_errors
    @injectable
    async def get_all_users_by_role(
        self,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list]:
        """
        Retorna los usuarios que tienen el rol especificado.
        """
        from sqlalchemy.future import select
        from ..users.models import User as UserModel
        from ..users.schemas import RSUserBasic

        result = await db.execute(
            select(UserModel).where(UserModel.role_ref == role_id)
        )
        users = result.scalars().all()
        data = [
            RSUserBasic(
                id=u.id,
                uid=u.uid,
                username=u.username,
                email=u.email,
                full_name=u.full_name,
            )
            for u in users
        ]
        return data, None

    @handle_service_errors
    @injectable
    async def search_users_not_in_role(
        self,
        role_id: int,
        query: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list]:
        """
        Busca usuarios que NO tienen el rol especificado y matchean la query.
        """
        from sqlalchemy.future import select
        from ..users.models import User as UserModel
        from ..users.schemas import RSUserBasic

        stmt = select(UserModel).where(
            UserModel.role_ref != role_id,
            UserModel.deleted_at.is_(None),
        )

        if query:
            like = f"%{query}%"
            stmt = stmt.where(
                (UserModel.username.ilike(like))
                | (UserModel.full_name.ilike(like))
                | (UserModel.email.ilike(like))
            )

        stmt = stmt.limit(20)
        result = await db.execute(stmt)
        users = result.scalars().all()
        data = [
            RSUserBasic(
                id=u.id,
                uid=u.uid,
                username=u.username,
                email=u.email,
                full_name=u.full_name,
            )
            for u in users
        ]
        return data, None

    @handle_service_errors
    @injectable
    async def assign_role_to_user(
        self,
        user_id: int,
        role_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        """
        Asigna un rol a un usuario.
        """
        from sqlalchemy.future import select
        from ..users.models import User as UserModel

        result = await db.execute(
            select(UserModel).where(UserModel.id == user_id)
        )
        user = result.scalar_one_or_none()
        if not user:
            from core.lib.decorators.exceptions import BaseError
            class UserNotFoundErr(BaseError):
                message = "User not found"
                status_code = 404
            return None, UserNotFoundErr()

        user.role_ref = role_id
        await db.commit()
        return None, None
