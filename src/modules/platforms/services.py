from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service
from .repository import PlatformsRepository
from .schemas import PlatformManifestDraft, PlatformManifestRead
from .exceptions import PlatformManifestNotFoundError, PlatformManifestVersionConflictError


@Repositories(PlatformsRepository)
class PlatformsService(Service):
    PlatformsRepository: PlatformsRepository

    @injectable
    async def list_manifests(self, db: AsyncSession = Depends(get_async_db)) -> tuple[list[PlatformManifestRead] | None, None]:
        return await self.PlatformsRepository.list_all(db=db), None

    @injectable
    async def create_draft(self, manifest: dict, user_id: int,
                           db: AsyncSession = Depends(get_async_db)) -> tuple[PlatformManifestRead | None, Exception | None]:
        validated = PlatformManifestDraft.model_validate(manifest)
        result = await self.PlatformsRepository.create(validated.model_dump(mode="json"), user_id, db=db)
        return result, None

    @injectable
    async def publish(self, manifest_id: str, version: str,
                      db: AsyncSession = Depends(get_async_db)) -> tuple[PlatformManifestRead | None, None]:
        return await self.PlatformsRepository.publish(manifest_id, version, db=db), None

    @injectable
    async def edit_published(
        self, manifest_id: str, source_version: str, manifest: dict, user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> tuple[PlatformManifestRead | None, Exception | None]:
        validated = PlatformManifestDraft.model_validate(manifest)
        if validated.manifest_id != manifest_id or validated.version == source_version:
            return None, PlatformManifestVersionConflictError()
        result = await self.PlatformsRepository.edit_published(
            manifest_id, source_version, validated.model_dump(mode="json"), user_id, db=db,
        )
        if result is None:
            return None, PlatformManifestNotFoundError()
        return result, None

    @injectable
    async def get_published(self, client: str, domain: str, extension_version: str,
                            db: AsyncSession = Depends(get_async_db)) -> tuple[PlatformManifestRead | None, None]:
        return await self.PlatformsRepository.get_published(client, domain, extension_version, db=db), None
