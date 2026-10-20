import uuid
from core.lib.decorators.injectable import injectable

from core.lib.register.service import Service
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.exceptions import handle_service_errors

from .repository import MediaRepository
from .schemas import CreateMediaResource, MediaResource as MediaResourceSchema, MediaKind
from .validation import _validate_media, _get_mime_type
from .exceptions import ServiceResult, MediaNotFoundError
from core.lib.dependencies.storage import StorageDep


@Repositories(MediaRepository)
class MediaService(Service):
    MediaRepository: MediaRepository

    @injectable
    @handle_service_errors
    async def upload(
        self,
        kind: MediaKind,
        data: bytes,
        filename: str,
        ref_user: int | None,
        provider: StorageDep,
    ) -> ServiceResult[MediaResourceSchema]:
        _validate_media(data, kind=kind)

        kind_str = kind.value if isinstance(kind, MediaKind) else str(kind)
        mime_type = _get_mime_type(data, kind=kind)
        extension = {
            "image/jpeg": "jpg",
            "image/png": "png",
            "image/webp": "webp",
            "image/x-icon": "ico",
        }.get(mime_type, "bin")
        ext = extension
        key = f"{kind_str}s/{uuid.uuid4()}.{ext}"
        provider.save(key, data)

        payload = CreateMediaResource(
            kind=kind,
            key=key,
            original_filename=filename,
            mime_type=mime_type,
            size=len(data),
            provider=type(provider).__name__.lower().replace("provider", ""),
            ref_user=ref_user,
        )
        resource = await self.MediaRepository.create(payload)
        return resource, None

    @injectable
    @handle_service_errors
    async def get_for_user(
        self,
        kind: MediaKind,
        ref_user: int,
    ) -> ServiceResult[MediaResourceSchema]:
        resource = await self.MediaRepository.get_by_user_and_kind(kind, ref_user)
        if not resource:
            return None, None
        return resource, None

    @injectable
    @handle_service_errors
    async def delete_resource(
        self,
        resource_id: int | str,
        provider: StorageDep,
    ) -> ServiceResult[None]:
        resource = await self.MediaRepository.get_by_id(resource_id)
        if not resource:
            return None, MediaNotFoundError()

        provider.delete(resource.key)
        await self.MediaRepository.delete(resource_id)
        return None, None
