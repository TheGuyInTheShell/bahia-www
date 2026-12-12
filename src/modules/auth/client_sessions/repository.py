from datetime import datetime

from fastapi import Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import ClientSession
from .schemas import ClientSessionData, CreateClientSession


class ClientSessionRepository(Repository):
    @injectable
    async def create(
        self,
        data: CreateClientSession,
        db: AsyncSession = Depends(get_async_db),
    ) -> ClientSessionData:
        session = ClientSession(**data.model_dump())
        db.add(session)
        await db.flush()
        await db.commit()
        return ClientSessionData.model_validate(session)

    @injectable
    async def get_active_by_refresh_hash(
        self,
        refresh_hash: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ClientSessionData | None:
        result = await db.execute(
            select(ClientSession).where(
                ClientSession.refresh_hash == refresh_hash,
                ClientSession.revoked_at.is_(None),
            )
        )
        session = result.scalar_one_or_none()
        return ClientSessionData.model_validate(session) if session else None

    @injectable
    async def get_active_by_sid(
        self,
        sid: str,
        now: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> ClientSessionData | None:
        result = await db.execute(
            select(ClientSession).where(
                ClientSession.sid == sid,
                ClientSession.revoked_at.is_(None),
                ClientSession.expires_at > now,
            )
        )
        session = result.scalar_one_or_none()
        return ClientSessionData.model_validate(session) if session else None

    @injectable
    async def rotate(
        self,
        old_refresh_hash: str,
        new_refresh_hash: str,
        expires_at: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        result = await db.execute(
            update(ClientSession)
            .where(
                ClientSession.refresh_hash == old_refresh_hash,
                ClientSession.revoked_at.is_(None),
            )
            .values(refresh_hash=new_refresh_hash, expires_at=expires_at)
        )
        changed = result.rowcount == 1
        if changed:
            await db.commit()
        return changed

    @injectable
    async def revoke_by_sid(
        self,
        sid: str,
        now: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        """Revoca la sesión por su id, no por el hash rotado del refresh.

        El presentador ya demostró posesión de un token firmado de esta
        sesión; cualquier rotación intermedia no debe impedir el logout.
        """
        result = await db.execute(
            update(ClientSession)
            .where(
                ClientSession.sid == sid,
                ClientSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        changed = result.rowcount == 1
        if changed:
            await db.commit()
        return changed

    @injectable
    async def revoke_by_client_id(
        self,
        client_id: str,
        now: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> int:
        result = await db.execute(
            update(ClientSession)
            .where(
                ClientSession.client_id == client_id,
                ClientSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        changed = result.rowcount or 0
        if changed:
            await db.commit()
        return changed
