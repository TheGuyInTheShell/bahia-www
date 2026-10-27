import pytest
from pydantic import ValidationError

from src.modules.platforms.schemas import PlatformManifestDraft


def manifest(**updates):
    value = {
        "manifest_id": "chatgpt-web",
        "schema_version": 1,
        "version": "1.0.0",
        "client": "chatgpt-web",
        "domains": ["chatgpt.com"],
        "extension_compatibility": {"min": "0.1.0", "max_exclusive": "2.0.0"},
        "selectors": {
            "message_container": "[data-message-author-role]",
            "message_body": ".markdown",
            "message_role": "[data-message-author-role]",
            "composer": "#prompt-textarea",
        },
        "role_values": {"user": ["user"], "assistant": ["assistant"]},
        "composer_kind": "contenteditable",
        "submit_mode": "disabled",
        "issued_at": "2026-10-26T00:00:00Z",
    }
    value.update(updates)
    return value


def test_platform_manifest_accepts_other_provider():
    draft = PlatformManifestDraft.model_validate(manifest())
    assert draft.client == "chatgpt-web"


@pytest.mark.parametrize("updates", [
    {"script": "alert(1)"},
    {"domains": ["javascript:alert(1)"]},
    {"submit_mode": "execute-arbitrary-code"},
])
def test_platform_manifest_rejects_unsafe_or_unknown_values(updates):
    with pytest.raises(ValidationError):
        PlatformManifestDraft.model_validate(manifest(**updates))
