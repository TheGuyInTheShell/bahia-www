from typing import TypeVar
from core.lib.decorators.exceptions import BaseError, ServiceResult as CoreServiceResult

T = TypeVar("T")


class MediaError(BaseError):
    message = "A media error occurred."
    code = "MEDIA_ERROR"


class MediaTooLargeError(MediaError):
    message = "File exceeds maximum allowed size (2MB)."
    code = "MEDIA_TOO_LARGE"


class MediaTypeNotAllowedError(MediaError):
    message = "File type not allowed. Accepted: jpg, png, webp."
    code = "MEDIA_TYPE_NOT_ALLOWED"


class MediaNotFoundError(MediaError):
    message = "Media resource not found."
    code = "MEDIA_NOT_FOUND"


ServiceResult = CoreServiceResult[T]
