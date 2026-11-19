from unittest.mock import ANY, AsyncMock

import pytest
from pydantic import ValidationError

from src.modules.platforms.schemas import PlatformManifestRead
from src.modules.platforms.services import PlatformsService


def manifest(**updates):
    value = {
        "manifest_id": "gemini-web", "schema_version": 1, "version": "1.0.1",
        "client": "gemini-web", "domains": ["gemini.google.com"],
        "extension_compatibility": {"min": "0.1.0", "max_exclusive": "1.0.0"},
        "selectors": {"message_container": "user-query", "message_body": ".markdown",
                      "message_role": ".role", "composer": 'rich-textarea [contenteditable="true"]'},
        "role_values": {"user": ["You said"], "assistant": ["Gemini said"]},
        "composer_kind": "contenteditable", "submit_mode": "disabled",
        "issued_at": "2026-10-26T00:00:00Z",
    }
    value.update(updates)
    return value


@pytest.mark.asyncio
async def test_edit_published_validates_manifest_and_delegates_atomic_snapshot():
    service = PlatformsService()
    result = PlatformManifestRead(
        id=2, manifest_id="gemini-web", version="1.0.1", manifest=manifest(),
        status="published", enabled=True, created_by=9,
    )
    service.PlatformsRepository.edit_published = AsyncMock(return_value=result)

    edited, error = await service.edit_published(
        "gemini-web", "1.0.0", manifest(), user_id=9, db=object(),
    )

    assert error is None
    assert edited == result
    service.PlatformsRepository.edit_published.assert_awaited_once_with(
        "gemini-web", "1.0.0", ANY, 9, db=ANY,
    )
    assert service.PlatformsRepository.edit_published.await_args is not None
    saved_manifest = service.PlatformsRepository.edit_published.await_args.args[2]
    assert saved_manifest["manifest_id"] == "gemini-web"
    assert saved_manifest["version"] == "1.0.1"


@pytest.mark.asyncio
async def test_edit_published_rejects_invalid_manifest_before_repository_call():
    service = PlatformsService()
    service.PlatformsRepository.edit_published = AsyncMock()

    with pytest.raises(ValidationError):
        await service.edit_published(
            "gemini-web", "1.0.0", manifest(submit_mode="execute"), user_id=9, db=object(),
        )

    service.PlatformsRepository.edit_published.assert_not_awaited()
