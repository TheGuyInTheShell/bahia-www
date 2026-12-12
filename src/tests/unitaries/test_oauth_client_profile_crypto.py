import pytest
from cryptography.fernet import InvalidToken

from src.modules.auth.confidential_clients.crypto import (
    decrypt_client_secret,
    encrypt_client_secret,
)
from src.modules.auth.oauth_clients import safe_oauth_redirect_uri


def test_oauth_client_secret_is_encrypted_and_can_be_restored(monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(
        settings, "API_KEY_ENC_SECRET", "test-encryption-key-at-least-32-chars"
    )
    secret = "a-generated-oauth-client-secret"

    encrypted = encrypt_client_secret(secret)

    assert encrypted != secret
    assert decrypt_client_secret(encrypted) == secret


def test_encryption_uses_the_configured_key(monkeypatch):
    from core.config.settings import settings

    secret = "a-generated-oauth-client-secret"
    monkeypatch.setattr(settings, "API_KEY_ENC_SECRET", "first-encryption-key-at-least-32-chars")
    encrypted = encrypt_client_secret(secret)

    monkeypatch.setattr(settings, "API_KEY_ENC_SECRET", "second-encryption-key-at-least-32-chars")

    with pytest.raises(InvalidToken):
        decrypt_client_secret(encrypted)


def test_encryption_rejects_the_default_key(monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "API_KEY_ENC_SECRET", "change_me_encryption_secret")

    with pytest.raises(ValueError):
        encrypt_client_secret("secret")


def test_oauth_redirect_validation_requires_exact_https_or_loopback_uris():
    assert safe_oauth_redirect_uri("https://gemini.example/callback")
    assert safe_oauth_redirect_uri("http://localhost:3000/callback")
    assert not safe_oauth_redirect_uri("http://attacker.example/callback")
    assert not safe_oauth_redirect_uri("https://gemini.example/*")
    assert not safe_oauth_redirect_uri("https://user:pass@gemini.example/callback")
    assert not safe_oauth_redirect_uri(" https://gemini.example/callback")
