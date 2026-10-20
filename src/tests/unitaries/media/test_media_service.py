import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime

from src.modules.media.services import MediaService
from src.modules.media.schemas import MediaKind
from src.modules.media.exceptions import (
    MediaTooLargeError,
    MediaTypeNotAllowedError,
    MediaNotFoundError,
)


def mock_resource(id=1, kind="avatar", key="avatars/x.jpg",
                  original_filename="p.jpg", mime_type="image/jpeg",
                  size=50000, provider="filesystem", ref_user=1):
    from src.modules.media.schemas import MediaResource
    return MediaResource(
        id=id, uid="uid-1", kind=MediaKind.AVATAR, key=key,
        original_filename=original_filename, mime_type=mime_type,
        size=size, provider=provider, ref_user=ref_user,
        created_at=datetime.now()
    )


class TestMediaServiceUpload:
    @pytest.mark.asyncio
    async def test_upload_valid_jpeg(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_repo.create = AsyncMock(return_value=mock_resource())
        mock_provider = MagicMock()
        service.MediaRepository = mock_repo
        data = b"\xff\xd8\xff" + b"\x00" * 100

        result, err = await service.upload(
            kind=MediaKind.AVATAR, data=data, filename="photo.jpg", ref_user=1,
            provider=mock_provider
        )

        assert err is None
        assert result is not None
        assert result.kind == MediaKind.AVATAR
        mock_provider.save.assert_called_once()
        mock_repo.create.assert_awaited_once()
        assert mock_provider.save.call_args[0][0].startswith("avatars/")

    @pytest.mark.asyncio
    async def test_upload_too_large(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_provider = MagicMock()
        service.MediaRepository = mock_repo
        data = b"\xff\xd8\xff" + b"\x00" * (2 * 1024 * 1024 + 1)

        result, err = await service.upload(
            kind=MediaKind.AVATAR, data=data, filename="big.jpg", ref_user=1,
            provider=mock_provider
        )

        assert result is None
        assert isinstance(err, MediaTooLargeError)
        mock_provider.save.assert_not_called()
        mock_repo.create.assert_not_called()

    @pytest.mark.asyncio
    async def test_upload_bad_mime(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_provider = MagicMock()
        service.MediaRepository = mock_repo
        data = b"%PDF-1.4\ntrailer"

        result, err = await service.upload(
            kind=MediaKind.AVATAR, data=data, filename="doc.pdf", ref_user=1,
            provider=mock_provider
        )

        assert result is None
        assert isinstance(err, MediaTypeNotAllowedError)


class TestMediaServiceDelete:
    @pytest.mark.asyncio
    async def test_deletes_resource_and_file(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_repo.get_by_id = AsyncMock(return_value=mock_resource())
        mock_repo.delete = AsyncMock()
        mock_provider = MagicMock()
        service.MediaRepository = mock_repo

        result, err = await service.delete_resource(
            42, provider=mock_provider
        )

        assert err is None
        mock_provider.delete.assert_called_once_with("avatars/x.jpg")
        mock_repo.delete.assert_awaited_once_with(42)

    @pytest.mark.asyncio
    async def test_delete_not_found(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_repo.get_by_id = AsyncMock(return_value=None)
        mock_provider = MagicMock()
        service.MediaRepository = mock_repo

        result, err = await service.delete_resource(
            999, provider=mock_provider
        )

        assert result is None
        assert isinstance(err, MediaNotFoundError)


class TestMediaServiceGetForUser:
    @pytest.mark.asyncio
    async def test_returns_resource(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_repo.get_by_user_and_kind = AsyncMock(return_value=mock_resource())
        service.MediaRepository = mock_repo

        result, err = await service.get_for_user(MediaKind.AVATAR, 1)
        assert err is None
        assert result is not None
        assert result.ref_user == 1

    @pytest.mark.asyncio
    async def test_returns_none_for_no_match(self):
        service = MediaService()
        mock_repo = AsyncMock()
        mock_repo.get_by_user_and_kind = AsyncMock(return_value=None)
        service.MediaRepository = mock_repo

        result, err = await service.get_for_user(MediaKind.AVATAR, 999)
        assert err is None
        assert result is None
