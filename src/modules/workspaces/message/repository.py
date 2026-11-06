"""Repositorio del módulo de Message.

Única capa que toca la base de Workspaces para el concepto Message. El
historial se lee en orden estable ``(created_at, id)`` y el cursor es
exclusivo: un cliente que reconecta no duplica.
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import MESSAGE_PERSISTED, MESSAGE_REQUEST
from .models import Message
from .schemas import MessageRead


class MessageRepository(Repository):
    @injectable
    async def create_message(
        self,
        workspace_id: int,
        session_id: int,
        sender_user_id: int,
        sender_actor_id: int | None,
        recipient_session_id: int | None,
        recipient_actor_id: int | None,
        body: str,
        kind: str = MESSAGE_REQUEST,
        language: str = "en",
        correlation_id: str | None = None,
        operation_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> MessageRead:
        row = Message(
            workspace_id=workspace_id,
            session_id=session_id,
            sender_user_id=sender_user_id,
            sender_actor_id=sender_actor_id,
            recipient_session_id=recipient_session_id,
            recipient_actor_id=recipient_actor_id,
            body=body,
            language=language,
            kind=kind,
            correlation_id=correlation_id,
            operation_id=operation_id,
            status=MESSAGE_PERSISTED,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_message(
        self,
        message_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[MessageRead]:
        row = await Message.find_one(db, message_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def get_request_by_correlation(
        self,
        workspace_id: int,
        correlation_id: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[MessageRead]:
        """Solicitud original de una correlación, dentro del Workspace.

        Solo un mensaje ``request`` vigente abre la correlación; una
        respuesta con la misma clave no sirve como origen y una solicitud
        de otro Workspace no se revela.
        """
        stmt = (
            select(Message)
            .where(
                Message.workspace_id == workspace_id,
                Message.correlation_id == correlation_id,
                Message.kind == MESSAGE_REQUEST,
                Message.is_deleted.is_(False),
            )
            .order_by(Message.id.desc())
            .limit(1)
        )
        row = (await db.execute(stmt)).scalars().first()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_messages(
        self,
        workspace_id: int,
        participant_session_ids: list[int],
        after: tuple[datetime, int] | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[MessageRead]:
        """Mensajes de las sesiones participantes, en orden estable.

        El filtro es de participación, no de pertenencia al Workspace: una
        sesión ve lo que envió y lo que recibió, nunca el cuerpo de una
        conversación ajena. Sin sesiones participantes no hay resultados.
        """
        if not participant_session_ids:
            return []

        stmt = select(Message).where(
            Message.workspace_id == workspace_id,
            Message.is_deleted.is_(False),
            (Message.session_id.in_(participant_session_ids))
            | (Message.recipient_session_id.in_(participant_session_ids)),
        )
        if after is not None:
            created_at, row_id = after
            stmt = stmt.where(
                (Message.created_at > created_at)
                | ((Message.created_at == created_at) & (Message.id > row_id))
            )
        stmt = stmt.order_by(Message.created_at, Message.id).limit(limit)
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def update_message_status(
        self,
        message_id: int,
        status: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[MessageRead]:
        row = await Message.find_one(db, message_id)
        if row is None:
            return None
        row.status = status
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> MessageRead:
        return MessageRead(
            id=row.id,
            workspace_id=row.workspace_id,
            session_id=row.session_id,
            sender_user_id=row.sender_user_id,
            sender_actor_id=row.sender_actor_id,
            recipient_session_id=row.recipient_session_id,
            recipient_actor_id=row.recipient_actor_id,
            correlation_id=row.correlation_id,
            operation_id=row.operation_id,
            body=row.body,
            language=row.language,
            kind=row.kind,
            status=row.status,
            created_at=row.created_at,
        )
