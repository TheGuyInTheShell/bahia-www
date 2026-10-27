from datetime import datetime

from fastapi import Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import ClientGrant
from .schemas import ClientGrantData, CreateClientGrant


class ClientGrantRepository(Repository):
    @injectable
    async def create(
        self,
        data: CreateClientGrant,
        db: AsyncSession = Depends(get_async_db),
    ) -> ClientGrantData:
        grant = ClientGrant(**data.model_dump())
        db.add(grant)
        await db.flush()
        await db.commit()
        return ClientGrantData.model_validate(grant)

    @injectable
    async def get_by_secret_hash(
        self,
        secret_hash: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ClientGrantData | None:
        result = await db.execute(
            select(ClientGrant).where(ClientGrant.secret_hash == secret_hash)
        )
        grant = result.scalar_one_or_none()
        return ClientGrantData.model_validate(grant) if grant else None

    @injectable
    async def get_by_user_code_hash(
        self,
        user_code_hash: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ClientGrantData | None:
        result = await db.execute(
            select(ClientGrant).where(ClientGrant.user_code_hash == user_code_hash)
        )
        grant = result.scalar_one_or_none()
        return ClientGrantData.model_validate(grant) if grant else None

    @injectable
    async def transition(
        self,
        grant_id: int,
        expected_status: str,
        status: str,
        user_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        values: dict[str, object] = {"status": status}
        if user_id is not None:
            values["user_id"] = user_id
        result = await db.execute(
            update(ClientGrant)
            .where(ClientGrant.id == grant_id, ClientGrant.status == expected_status)
            .values(**values)
        )
        changed = result.rowcount == 1
        if changed:
            await db.commit()
        return changed

    @injectable
    async def record_poll(
        self,
        grant_id: int,
        expected_last_poll_at: datetime | None,
        now: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        """Compare-and-swap the poll timestamp to prevent concurrent polling."""
        result = await db.execute(
            update(ClientGrant)
            .where(
                ClientGrant.id == grant_id,
                ClientGrant.last_poll_at.is_(None)
                if expected_last_poll_at is None
                else ClientGrant.last_poll_at == expected_last_poll_at,
            )
            .values(last_poll_at=now)
        )
        changed = result.rowcount == 1
        if changed:
            await db.commit()
        return changed

    @injectable
    async def increase_poll_interval(
        self,
        grant_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        result = await db.execute(
            update(ClientGrant)
            .where(ClientGrant.id == grant_id)
            .values(interval_seconds=ClientGrant.interval_seconds + 5)
        )
        changed = result.rowcount == 1
        if changed:
            await db.commit()
        return changed
