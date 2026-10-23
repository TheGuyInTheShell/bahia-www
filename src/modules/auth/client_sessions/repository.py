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
    async def revoke(
        self,
        refresh_hash: str,
        now: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        result = await db.execute(
            update(ClientSession)
            .where(
                ClientSession.refresh_hash == refresh_hash,
                ClientSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        changed = result.rowcount == 1
        if changed:
            await db.commit()
        return changed
