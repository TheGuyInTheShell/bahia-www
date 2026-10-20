from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.decorators.injectable import injectable

from core.database import get_async_db
from core.lib.register.repository import Repository

from .models import MediaResource as MediaResourceModel
from .schemas import CreateMediaResource, MediaResource as MediaResourceSchema, MediaKind


class MediaRepository(Repository):
    @injectable
    async def get_by_id(
        self,
        resource_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MediaResourceSchema | None:
        row = await MediaResourceModel.find_one(db, resource_id)
        if not row:
            return None
        return self._to_schema(row)

    @injectable
    async def get_by_key(
        self,
        key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MediaResourceSchema | None:
        row = await MediaResourceModel.find_one(db, key)
        if not row:
            return None
        return self._to_schema(row)

    @injectable
    async def get_by_user_and_kind(
        self,
        kind: MediaKind,
        ref_user: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MediaResourceSchema | None:
        from sqlalchemy import select
        query = (
            select(MediaResourceModel)
            .where(
                MediaResourceModel.kind == kind,
                MediaResourceModel.ref_user == ref_user,
                MediaResourceModel.deleted_at.is_(None),
            )
            .order_by(MediaResourceModel.created_at.desc())
            .limit(1)
        )
        result = await db.execute(query)
        row = result.scalars().first()
        if not row:
            return None
        return self._to_schema(row)

    @injectable
    async def create(
        self,
        payload: CreateMediaResource,
        db: AsyncSession = Depends(get_async_db),
    ) -> MediaResourceSchema:
        row = MediaResourceModel(
            kind=payload.kind.value,
            key=payload.key,
            original_filename=payload.original_filename,
            mime_type=payload.mime_type,
            size=payload.size,
            provider=payload.provider,
            ref_user=payload.ref_user,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def delete(
        self,
        resource_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        await MediaResourceModel.delete(db, resource_id)

    def _to_schema(self, row) -> MediaResourceSchema:
        return MediaResourceSchema(
            id=row.id,
            uid=row.uid,
            kind=row.kind,
            key=row.key,
            original_filename=row.original_filename,
            mime_type=row.mime_type,
            size=row.size,
            provider=row.provider,
            ref_user=row.ref_user,
            created_at=row.created_at,
        )
