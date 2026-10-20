import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.modules.media.repository import MediaRepository
from src.modules.media.schemas import CreateMediaResource, MediaKind


def mock_media_row(uid="test-uid", kind="avatar", key="avatars/abc.jpg",
                   original_filename="photo.jpg", mime_type="image/jpeg",
                   size=50000, provider="filesystem", ref_user=1):
    row = MagicMock()
    row.id = 42
    row.uid = uid
    row.kind = kind
    row.key = key
    row.original_filename = original_filename
    row.mime_type = mime_type
    row.size = size
    row.provider = provider
    row.ref_user = ref_user
    return row


def mock_create_payload():
    return CreateMediaResource(
        kind=MediaKind.AVATAR, key="avatars/uuid.jpg",
        original_filename="pic.jpg", mime_type="image/jpeg",
        size=50000, provider="filesystem", ref_user=1
    )


class TestMediaRepositoryGetById:
    @pytest.mark.asyncio
    async def test_returns_schema_when_found(self):
        repo = MediaRepository()
        mock_row = mock_media_row()
        with patch("src.modules.media.repository.MediaResourceModel") as MockModel:
            MockModel.find_one = AsyncMock(return_value=mock_row)
            result = await repo.get_by_id(42)
            assert result is not None
            assert result.id == 42
            assert result.key == "avatars/abc.jpg"
            assert result.kind == MediaKind.AVATAR

    @pytest.mark.asyncio
    async def test_returns_none_when_not_found(self):
        repo = MediaRepository()
        with patch("src.modules.media.repository.MediaResourceModel") as MockModel:
            MockModel.find_one = AsyncMock(return_value=None)
            result = await repo.get_by_id(999)
            assert result is None


class TestMediaRepositoryCreate:
    @pytest.mark.asyncio
    async def test_create_returns_schema(self):
        repo = MediaRepository()
        mock_row = mock_media_row()
        mock_row.save = AsyncMock()
        with patch("src.modules.media.repository.MediaResourceModel") as MockModel:
            MockModel.return_value = mock_row
            payload = mock_create_payload()
            result = await repo.create(payload)
            assert result.id == 42
            assert result.key == "avatars/abc.jpg"
            mock_row.save.assert_awaited_once()


class TestMediaRepositoryDelete:
    @pytest.mark.asyncio
    async def test_delete_delegates_to_model(self):
        repo = MediaRepository()
        with patch("src.modules.media.repository.MediaResourceModel") as MockModel:
            MockModel.delete = AsyncMock()
            await repo.delete(42)
            MockModel.delete.assert_awaited_once()


class TestMediaRepositoryGetByUserAndKind:
    @pytest.mark.asyncio
    async def test_returns_resource_for_user(self):
        repo = MediaRepository()
        mock_row = mock_media_row()
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = mock_row
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_by_user_and_kind(MediaKind.AVATAR, 1, db=mock_db)
        assert result is not None
        assert result.ref_user == 1

    @pytest.mark.asyncio
    async def test_returns_none_when_no_match(self):
        repo = MediaRepository()
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = None
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_by_user_and_kind(MediaKind.AVATAR, 999, db=mock_db)
        assert result is None
