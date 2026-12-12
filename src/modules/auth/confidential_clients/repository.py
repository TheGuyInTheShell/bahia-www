from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import ConfidentialOAuthClient
from .schemas import ConfidentialOAuthClientData


class ConfidentialOAuthClientRepository(Repository):
    @injectable
    async def list_profiles(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> list[ConfidentialOAuthClientData]:
        result = await db.execute(
            select(ConfidentialOAuthClient)
            .where(ConfidentialOAuthClient.is_deleted.is_(False))
            .order_by(ConfidentialOAuthClient.provider, ConfidentialOAuthClient.name)
        )
        return [
            ConfidentialOAuthClientData.model_validate(row)
            for row in result.scalars().all()
        ]

    @injectable
    async def get_by_client_id(
        self, client_id: str, db: AsyncSession = Depends(get_async_db)
    ) -> ConfidentialOAuthClientData | None:
        result = await db.execute(
            select(ConfidentialOAuthClient).where(
                ConfidentialOAuthClient.client_id == client_id,
                ConfidentialOAuthClient.is_deleted.is_(False),
            )
        )
        row = result.scalar_one_or_none()
        return ConfidentialOAuthClientData.model_validate(row) if row else None

    @injectable
    async def create(
        self, data: ConfidentialOAuthClientData, db: AsyncSession = Depends(get_async_db)
    ) -> ConfidentialOAuthClientData:
        row = ConfidentialOAuthClient(**data.model_dump())
        db.add(row)
        await db.flush()
        await db.commit()
        await db.refresh(row)
        return ConfidentialOAuthClientData.model_validate(row)

    @injectable
    async def update(
        self,
        client_id: str,
        *,
        name: str,
        redirect_uris: list[str],
        token_endpoint_auth_method: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ConfidentialOAuthClientData | None:
        row = await self._get_row(client_id, db)
        if row is None:
            return None
        row.name = name
        row.redirect_uris = redirect_uris
        row.token_endpoint_auth_method = token_endpoint_auth_method
        await db.commit()
        await db.refresh(row)
        return ConfidentialOAuthClientData.model_validate(row)

    @injectable
    async def delete(
        self, client_id: str, db: AsyncSession = Depends(get_async_db)
    ) -> bool:
        row = await self._get_row(client_id, db)
        if row is None:
            return False
        await db.delete(row)
        await db.commit()
        return True

    async def _get_row(
        self, client_id: str, db: AsyncSession
    ) -> ConfidentialOAuthClient | None:
        result = await db.execute(
            select(ConfidentialOAuthClient).where(
                ConfidentialOAuthClient.client_id == client_id,
                ConfidentialOAuthClient.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()
