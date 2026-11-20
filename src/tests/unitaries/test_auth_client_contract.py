import pytest
from pydantic import ValidationError

from src.api.auth.types import (
    DeviceCodeRequest,
    DeviceCodeResponse,
    TokenRequest,
    TokenResponse,
)
from src.modules.auth.client_grants.models import ClientGrant
from src.modules.auth.client_grants.schemas import CreateClientGrant
from src.modules.auth.client_sessions.models import ClientSession
from src.modules.auth.repository import AuthRepository


def test_device_code_response_uses_rfc8628_field_names_and_defaults():
    response = DeviceCodeResponse(
        device_code="opaque-device-secret",
        user_code="ABCD2345",
        verification_uri="https://api.example.test/api/v1/auth/device/verify",
        verification_uri_complete="https://api.example.test/api/v1/auth/device/verify?user_code=ABCD2345",
        expires_in=600,
    )

    assert response.interval == 5
    assert response.model_dump()["device_code"] == "opaque-device-secret"


def test_token_response_never_allows_non_bearer_token_type():
    with pytest.raises(ValidationError):
        TokenResponse.model_validate(
            {
                "access_token": "access",
                "token_type": "Basic",
                "expires_in": 3600,
                "refresh_token": "refresh",
            }
        )


def test_device_code_request_requires_a_first_party_client_id():
    with pytest.raises(ValidationError):
        DeviceCodeRequest(client_id="")


def test_token_request_accepts_only_supported_grant_types():
    with pytest.raises(ValidationError):
        TokenRequest.model_validate(
            {"grant_type": "password", "client_id": "bahia-extension"}
        )


def test_client_grant_model_has_separate_secret_and_user_code_hashes():
    columns = ClientGrant.__table__.columns

    assert "secret_hash" in columns
    assert "user_code_hash" in columns
    assert "status" in columns
    assert "expires_at" in columns
    assert "secret" not in columns
    assert "user_code" not in columns


def test_client_grant_schema_requires_hashes_and_expiry():
    with pytest.raises(ValidationError):
        CreateClientGrant.model_validate({"client_id": "bahia-extension"})


def test_client_session_persists_refresh_hash_and_revocation_state():
    columns = ClientSession.__table__.columns

    assert "refresh_hash" in columns
    assert "revoked_at" in columns
    assert "refresh_token" not in columns


def test_client_session_binds_tokens_to_a_revocable_session_id():
    columns = ClientSession.__table__.columns

    assert "sid" in columns
    assert columns["sid"].nullable is False


def test_auth_repository_exposes_user_lookup_by_id_for_client_grants():
    assert callable(getattr(AuthRepository, "get_by_id", None))
