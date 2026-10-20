from datetime import datetime
from enum import Enum
from typing import Optional, Union

from pydantic import BaseModel


class MediaKind(str, Enum):
    AVATAR = "avatar"
    ELEMENT_IMAGE = "element_image"


class CreateMediaResource(BaseModel):
    kind: MediaKind
    key: str
    original_filename: str
    mime_type: str
    size: int
    provider: str
    ref_user: Optional[Union[int, str]] = None


class MediaResource(BaseModel):
    id: int
    uid: str
    kind: MediaKind
    key: str
    original_filename: str
    mime_type: str
    size: int
    provider: str
    ref_user: Optional[Union[int, str]] = None
    created_at: datetime
