"""Repositorio del módulo de ChatSession.

Única capa que toca la base de Workspaces para el concepto ChatSession.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from ..actor.models import ActorProfile
from ..membership.constants import MEMBERSHIP_ACTIVE
from ..membership.models import WorkspaceMembership
from .constants import SESSION_ACTIVE
from .models import ChatSession
from .schemas import ChatSessionRead, RecipientSessionRead


class SessionRepository(Repository):
    @injectable
    async def create_session(
        self,
        workspace_id: int,
        owner_user_id: int,
        actor_profile_id: int | None,
        kind: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ChatSessionRead:
        row = ChatSession(
            workspace_id=workspace_id,
            owner_user_id=owner_user_id,
            actor_profile_id=actor_profile_id,
            kind=kind,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_active_session_for_actor(
        self,
        workspace_id: int,
        owner_user_id: int,
        actor_profile_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ChatSessionRead]:
        """Sesión activa más reciente del Actor dentro del Workspace.

        Reutilizarla evita que cada conversación cree una sesión distinta y
        que un mensaje dirigido al Actor se pierda en una sesión histórica.
        """
        stmt = (
            select(ChatSession)
            .where(
                ChatSession.workspace_id == workspace_id,
                ChatSession.owner_user_id == owner_user_id,
                ChatSession.actor_profile_id == actor_profile_id,
                ChatSession.status == SESSION_ACTIVE,
                ChatSession.is_deleted.is_(False),
            )
            .order_by(ChatSession.id.desc())
            .limit(1)
        )
        row = (await db.execute(stmt)).scalars().first()
        return None if row is None else self._to_schema(row)

    @injectable
    async def get_session(
        self,
        session_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ChatSessionRead]:
        row = await ChatSession.find_one(db, session_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_sessions(
        self,
        workspace_id: int,
        user_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[ChatSessionRead]:
        stmt = select(ChatSession).where(
            ChatSession.workspace_id == workspace_id,
            ChatSession.is_deleted.is_(False),
        )
        if user_id is not None:
            stmt = stmt.where(ChatSession.owner_user_id == user_id)
        rows = (await db.execute(stmt.order_by(ChatSession.id))).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def list_recipient_sessions(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[RecipientSessionRead]:
        """Sesiones alcanzables para dirigir mensajes.

        El cruce exige tres vigencias a la vez: la sesión está activa y no
        borrada, su dueño conserva la membresía actual en el Workspace y el
        Actor seleccionado pertenece a ese dueño y a ese Workspace. Expone
        título y descripción de conocimiento del Actor, nunca datos del User
        ni mensajes.
        """
        stmt = (
            select(
                ChatSession.id,
                ActorProfile.id,
                ActorProfile.title,
                ActorProfile.knowledge_description,
                ChatSession.owner_user_id,
                ChatSession.created_at,
            )
            .join(ActorProfile, ActorProfile.id == ChatSession.actor_profile_id)
            .join(
                WorkspaceMembership,
                (WorkspaceMembership.workspace_id == ChatSession.workspace_id)
                & (WorkspaceMembership.user_id == ChatSession.owner_user_id),
            )
            .where(
                ChatSession.workspace_id == workspace_id,
                ChatSession.status == SESSION_ACTIVE,
                ChatSession.is_deleted.is_(False),
                ActorProfile.workspace_id == workspace_id,
                ActorProfile.user_id == ChatSession.owner_user_id,
                ActorProfile.is_deleted.is_(False),
                WorkspaceMembership.status == MEMBERSHIP_ACTIVE,
                WorkspaceMembership.is_deleted.is_(False),
            )
            .order_by(ChatSession.id)
        )
        rows = (await db.execute(stmt)).all()
        return [
            RecipientSessionRead(
                session_id=row[0],
                actor_id=row[1],
                actor_title=row[2],
                knowledge_description=row[3],
                user_id=row[4],
                created_at=row[5],
            )
            for row in rows
        ]

    def _to_schema(self, row) -> ChatSessionRead:
        return ChatSessionRead(
            id=row.id,
            workspace_id=row.workspace_id,
            owner_user_id=row.owner_user_id,
            actor_profile_id=row.actor_profile_id,
            kind=row.kind,
            status=row.status,
            created_at=row.created_at,
        )
