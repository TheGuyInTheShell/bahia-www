from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository
from .models import PlatformManifest
from .schemas import PlatformManifestRead


class PlatformsRepository(Repository):
    @injectable
    async def list_all(self, db: AsyncSession = Depends(get_async_db)) -> list[PlatformManifestRead]:
        rows = (await db.execute(select(PlatformManifest).where(
            PlatformManifest.is_deleted.is_(False)
        ).order_by(PlatformManifest.manifest_id, PlatformManifest.version))).scalars().all()
        return [PlatformManifestRead.from_model(row) for row in rows]

    @injectable
    async def create(self, manifest: dict, created_by: int,
                     db: AsyncSession = Depends(get_async_db)) -> PlatformManifestRead:
        row = PlatformManifest(manifest_id=manifest["manifest_id"], version=manifest["version"],
                               manifest=manifest, status="draft", enabled=True, created_by=created_by)
        await row.save(db)
        await db.refresh(row)
        return PlatformManifestRead.from_model(row)

    @injectable
    async def get_published(self, client: str, domain: str, extension_version: str,
                            db: AsyncSession = Depends(get_async_db)) -> PlatformManifestRead | None:
        rows = (await db.execute(select(PlatformManifest).where(
            PlatformManifest.manifest_id == client,
            PlatformManifest.status == "published",
            PlatformManifest.enabled.is_(True),
            PlatformManifest.is_deleted.is_(False),
        ).order_by(PlatformManifest.id.desc()))).scalars().all()
        for row in rows:
            if domain in row.manifest.get("domains", []):
                compatibility = row.manifest.get("extension_compatibility", {})
                if not _version_in_range(extension_version, compatibility.get("min", ""),
                                         compatibility.get("max_exclusive", "")):
                    continue
                return PlatformManifestRead.from_model(row)
        return None

    @injectable
    async def publish(self, manifest_id: str, version: str,
                      db: AsyncSession = Depends(get_async_db)) -> PlatformManifestRead | None:
        row = (await db.execute(select(PlatformManifest).where(
            PlatformManifest.manifest_id == manifest_id,
            PlatformManifest.version == version,
            PlatformManifest.is_deleted.is_(False),
        ))).scalar_one_or_none()
        if row is None:
            return None
        row.status = "published"
        await row.save(db)
        return PlatformManifestRead.from_model(row)

    @injectable
    async def edit_published(
        self, manifest_id: str, source_version: str, manifest: dict, user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> PlatformManifestRead | None:
        row = (await db.execute(select(PlatformManifest).where(
            PlatformManifest.manifest_id == manifest_id,
            PlatformManifest.version == source_version,
            PlatformManifest.status == "published",
            PlatformManifest.enabled.is_(True),
            PlatformManifest.is_deleted.is_(False),
        ).with_for_update())).scalar_one_or_none()
        if row is None:
            return None
        duplicate = (await db.execute(select(PlatformManifest.id).where(
            PlatformManifest.manifest_id == manifest_id,
            PlatformManifest.version == manifest["version"],
            PlatformManifest.is_deleted.is_(False),
        ))).scalar_one_or_none()
        if duplicate is not None:
            return None

        row.status = "snapshot"
        row.enabled = False
        updated = PlatformManifest(
            manifest_id=manifest_id,
            version=manifest["version"],
            manifest=manifest,
            status="published",
            enabled=True,
            created_by=user_id,
        )
        db.add(updated)
        await db.commit()
        await db.refresh(updated)
        return PlatformManifestRead.from_model(updated)


def _version_in_range(version: str, minimum: str, maximum: str) -> bool:
    try:
        def parts(value: str) -> tuple[int, int, int]:
            core = value.split("-", 1)[0].split("+", 1)[0]
            major, minor, patch = core.split(".")
            return int(major), int(minor), int(patch)
        return parts(minimum) <= parts(version) < parts(maximum)
    except (ValueError, AttributeError):
        return False
