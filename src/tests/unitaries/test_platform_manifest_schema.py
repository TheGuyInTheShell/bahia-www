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


def test_platform_manifest_accepts_notebooklm_without_provider_specific_api():
    draft = PlatformManifestDraft.model_validate(manifest(
        manifest_id="notebooklm-web",
        client="notebooklm-web",
        domains=["notebook.google.com", "notebooklm.google.com"],
        selectors={
            "message_container": "chat-panel chat-message",
            "message_body": '[data-testid="chat-message-text"]',
            "message_role": ".from-user-container, .to-user-container",
            "composer": "chat-panel query-box textarea.query-box-input",
            "send_control": 'chat-panel query-box [data-testid="chat-submit-button"] button',
        },
        role_values={"user": ["from-user-container"], "assistant": ["to-user-container"]},
        composer_kind="textarea",
        submit_mode="click_control",
    ))
    assert draft.client == "notebooklm-web"
    assert draft.domains == ["notebook.google.com", "notebooklm.google.com"]


@pytest.mark.parametrize("updates", [
    {"script": "alert(1)"},
    {"domains": ["javascript:alert(1)"]},
    {"submit_mode": "execute-arbitrary-code"},
])
def test_platform_manifest_rejects_unsafe_or_unknown_values(updates):
    with pytest.raises(ValidationError):
        PlatformManifestDraft.model_validate(manifest(**updates))
