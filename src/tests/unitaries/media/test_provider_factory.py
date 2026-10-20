import pytest
from fastapi import FastAPI, Request
from pathlib import Path

from src.modules.media.exceptions import MediaTooLargeError, MediaTypeNotAllowedError
from src.modules.media.validation import _get_mime_type, _validate_media
from core.lib.dependencies.storage import get_storage


class TestMimeDetection:
    def test_detect_jpeg(self):
        data = b"\xff\xd8\xff" + b"\x00" * 100
        assert _get_mime_type(data) == "image/jpeg"

    def test_detect_png(self):
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        assert _get_mime_type(data) == "image/png"

    def test_detect_webp(self):
        data = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 100
        assert _get_mime_type(data) == "image/webp"

    def test_detect_pdf_fails(self):
        data = b"%PDF-1.4\n" + b"\x00" * 100
        with pytest.raises(MediaTypeNotAllowedError):
            _get_mime_type(data)

    def test_detect_empty_data_fails(self):
        with pytest.raises(MediaTypeNotAllowedError):
            _get_mime_type(b"")


class TestValidateMedia:
    def test_valid_passes(self):
        data = b"\xff\xd8\xff" + b"\x00" * 100
        _validate_media(data)

    def test_too_large_raises(self):
        data = b"\xff\xd8\xff" + b"\x00" * (2 * 1024 * 1024 + 1)
        with pytest.raises(MediaTooLargeError):
            _validate_media(data)

    def test_bad_mime_raises(self):
        data = b"GIF89a" + b"\x00" * 100
        with pytest.raises(MediaTypeNotAllowedError):
            _validate_media(data)


class TestGetStorageDependency:
    @pytest.mark.asyncio
    async def test_returns_provider_when_present(self):
        from plugins.media.includes.provider import FilesystemProvider
        provider = FilesystemProvider(Path("/tmp/test"))
        app = FastAPI()
        app.state.STORAGE = provider

        scope = {"app": app, "type": "http"}
        request = Request(scope)
        result = await get_storage(request)
        assert result is provider

    @pytest.mark.asyncio
    async def test_raises_when_missing(self):
        app = FastAPI()
        scope = {"app": app, "type": "http"}
        request = Request(scope)
        with pytest.raises(RuntimeError, match="No StorageProvider registered"):
            await get_storage(request)
