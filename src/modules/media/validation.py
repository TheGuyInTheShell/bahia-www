from .exceptions import MediaTooLargeError, MediaTypeNotAllowedError
from .schemas import MediaKind

MAX_MEDIA_SIZE = 2 * 1024 * 1024  # 2MB

_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_WEBP_MAGIC = b"WEBP"
_WEBP_RIFF = b"RIFF"


def _get_mime_type(data: bytes, kind: MediaKind | None = None) -> str:
    if data.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(_PNG_MAGIC):
        return "image/png"
    if data.startswith(_WEBP_RIFF) and len(data) > 12 and data[8:12] == _WEBP_MAGIC:
        return "image/webp"
    raise MediaTypeNotAllowedError()


def _validate_media(
    data: bytes,
    max_size: int = MAX_MEDIA_SIZE,
    kind: MediaKind | None = None,
) -> None:
    if len(data) > max_size:
        raise MediaTooLargeError()

    _get_mime_type(data, kind)
