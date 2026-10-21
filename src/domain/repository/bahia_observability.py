"""Repositorio de observabilidad de la app bahía.

Consultas de solo lectura que atraviesan varios módulos del dominio de
Workspaces: workspaces con su número de miembros, sesiones abiertas con su
Actor, y el log de comandos.

El repositorio no cruza bases con SQL: cada almacén se consulta con su
propia sesión y la unión se hace en memoria por identificador. Las tres
bases no comparten tablas y no se pueden enlazar en una consulta.
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from src.modules.workspaces.actor.models import ActorProfile
from src.modules.workspaces.command.models import CommandLog
from src.modules.workspaces.membership.models import WorkspaceMembership
from src.modules.workspaces.session.models import ChatSession
from src.modules.workspaces.workspace.models import Workspace


class BahiaObservabilityRepository(Repository):
    """Lecturas agregadas para el panel de administración."""

    # --- Workspaces -------------------------------------------------------

    @injectable
    async def list_workspaces_with_counts(
        self,
        limit: int = 25,
        offset: int = 0,
        include_archived: bool = True,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[dict]:
        """Workspaces con su número de miembros y sesiones abiertas.

        El conteo de miembros es un subquery sobre la misma base: no hay
        joins entre almacenes.
        """
        member_count = (
            select(func.count(WorkspaceMembership.id))
            .where(
                WorkspaceMembership.workspace_id == Workspace.id,
                WorkspaceMembership.is_deleted.is_(False),
            )
            .correlate(Workspace)
            .scalar_subquery()
        )
        session_count = (
            select(func.count(ChatSession.id))
            .where(
                ChatSession.workspace_id == Workspace.id,
                ChatSession.is_deleted.is_(False),
                ChatSession.status == "active",
            )
            .correlate(Workspace)
            .scalar_subquery()
        )

        stmt = select(
            Workspace,
            member_count.label("member_count"),
            session_count.label("session_count"),
        ).where(Workspace.is_deleted.is_(False))

        if not include_archived:
            stmt = stmt.where(Workspace.status == "active")

        stmt = stmt.order_by(Workspace.id.desc()).limit(limit).offset(offset)
        rows = (await db.execute(stmt)).all()

        return [
            {
                "id": row[0].id,
                "uid": row[0].uid,
                "slug": row[0].slug,
                "title": row[0].title,
                "description": row[0].description,
                "visibility": row[0].visibility,
                "access_mode": row[0].access_mode,
                "status": row[0].status,
                "owner_user_id": row[0].owner_user_id,
                "repo_ref": row[0].repo_ref,
                "created_at": row[0].created_at,
                "member_count": int(row[1] or 0),
                "session_count": int(row[2] or 0),
            }
            for row in rows
        ]

    @injectable
    async def count_workspaces(
        self,
        include_archived: bool = True,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> int:
        stmt = select(func.count(Workspace.id)).where(Workspace.is_deleted.is_(False))
        if not include_archived:
            stmt = stmt.where(Workspace.status == "active")
        return int((await db.execute(stmt)).scalar() or 0)

    @injectable
    async def count_workspaces_by_status(
        self,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> dict[str, int]:
        """Workspaces agrupados por estado."""
        stmt = (
            select(Workspace.status, func.count(Workspace.id))
            .where(Workspace.is_deleted.is_(False))
            .group_by(Workspace.status)
        )
        rows = (await db.execute(stmt)).all()
        return {str(row[0]): int(row[1]) for row in rows}

    # --- Sesiones y Actores ----------------------------------------------

    @injectable
    async def list_active_sessions(
        self,
        limit: int = 25,
        offset: int = 0,
        workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[dict]:
        """Sesiones abiertas con su Actor y su workspace.

        Una sesión abierta es la que puede seguir escribiendo: es la
        actividad del workspace, no la presencia en línea.
        """
        stmt = (
            select(ChatSession, ActorProfile, Workspace)
            .join(ActorProfile, ActorProfile.id == ChatSession.actor_profile_id)
            .join(Workspace, Workspace.id == ChatSession.workspace_id)
            .where(
                ChatSession.is_deleted.is_(False),
                ChatSession.status == "active",
                Workspace.is_deleted.is_(False),
            )
        )
        if workspace_id is not None:
            stmt = stmt.where(ChatSession.workspace_id == workspace_id)

        stmt = stmt.order_by(ChatSession.id.desc()).limit(limit).offset(offset)
        rows = (await db.execute(stmt)).all()

        return [
            {
                "session_id": row[0].id,
                "user_id": row[0].owner_user_id,
                "workspace_id": row[0].workspace_id,
                "workspace_title": row[2].title,
                "workspace_slug": row[2].slug,
                "actor_profile_id": row[0].actor_profile_id,
                "actor_title": row[1].title,
                "actor_knowledge": row[1].knowledge_description,
                "kind": row[0].kind,
                "status": row[0].status,
                "created_at": row[0].created_at,
            }
            for row in rows
        ]

    @injectable
    async def count_active_sessions(
        self,
        workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> int:
        stmt = (
            select(func.count(ChatSession.id))
            .where(
                ChatSession.is_deleted.is_(False),
                ChatSession.status == "active",
            )
        )
        if workspace_id is not None:
            stmt = stmt.where(ChatSession.workspace_id == workspace_id)
        return int((await db.execute(stmt)).scalar() or 0)

    @injectable
    async def count_users_with_actors(
        self,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> int:
        """Usuarios distintos que han definido un Actor."""
        stmt = select(func.count(func.distinct(ActorProfile.user_id))).where(
            ActorProfile.is_deleted.is_(False)
        )
        return int((await db.execute(stmt)).scalar() or 0)

    # --- Comandos ---------------------------------------------------------

    @injectable
    async def count_commands(
        self,
        workspace_id: int | None = None,
        since: datetime | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> int:
        stmt = select(func.count(CommandLog.id)).where(CommandLog.is_deleted.is_(False))
        if workspace_id is not None:
            stmt = stmt.where(CommandLog.workspace_id == workspace_id)
        if since is not None:
            stmt = stmt.where(CommandLog.created_at >= since)
        return int((await db.execute(stmt)).scalar() or 0)

    @injectable
    async def count_commands_by_status(
        self,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> dict[str, int]:
        """Comandos agrupados por estado."""
        stmt = (
            select(CommandLog.status, func.count(CommandLog.id))
            .where(CommandLog.is_deleted.is_(False))
            .group_by(CommandLog.status)
        )
        rows = (await db.execute(stmt)).all()
        return {str(row[0]): int(row[1]) for row in rows}

    @injectable
    async def list_distinct_commands(
        self,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[str]:
        """Comandos registrados, para poblar el filtro del log."""
        stmt = (
            select(CommandLog.command)
            .where(CommandLog.is_deleted.is_(False), CommandLog.command.is_not(None))
            .distinct()
            .order_by(CommandLog.command)
        )
        return [str(row[0]) for row in (await db.execute(stmt)).all()]

    # --- Documentos -------------------------------------------------------

    @injectable
    async def count_documents(
        self,
        workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> int:
        from src.modules.workspaces.document.models import DocumentRef

        stmt = select(func.count(DocumentRef.id)).where(
            DocumentRef.is_deleted.is_(False)
        )
        if workspace_id is not None:
            stmt = stmt.where(DocumentRef.workspace_id == workspace_id)
        return int((await db.execute(stmt)).scalar() or 0)
