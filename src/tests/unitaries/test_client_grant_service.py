from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from src.modules.auth.client_grants.services import ClientGrantService


@pytest.mark.asyncio
async def test_device_authorization_returns_one_time_secrets_but_stores_only_hashes():
    repository = AsyncMock()
    repository.create.return_value = None
    service = ClientGrantService()
    service.ClientGrantRepository = repository

    response = await service.create_device_authorization("bahia-cli")

    assert len(response.device_code) >= 40
    assert len(response.user_code) == 8
    assert response.expires_in == 600
    assert response.interval == 5
    saved = repository.create.await_args.kwargs["data"]
    assert saved.secret_hash != response.device_code
    assert saved.user_code_hash != response.user_code
    assert saved.expires_at > datetime.now(timezone.utc) + timedelta(seconds=590)


@pytest.mark.asyncio
async def test_authorization_code_persists_the_authenticated_user_id():
    repository = AsyncMock()
    service = ClientGrantService()
    service.ClientGrantRepository = repository

    await service.create_authorization_code(
        client_id="bahia-extension",
        user_id=23,
        redirect_uri="https://ext.chromiumapp.org/",
        code_challenge="E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
    )

    saved = repository.create.await_args.kwargs["data"]
    assert saved.user_id == 23


@pytest.mark.asyncio
async def test_device_approval_is_compare_and_swap_and_binds_authenticated_user():
    repository = AsyncMock()
    repository.get_by_user_code_hash.return_value = type(
        "Grant", (), {"id": 4, "grant_type": "device_code", "status": "pending", "expires_at": datetime.now(timezone.utc) + timedelta(minutes=1)}
    )()
    repository.transition.return_value = True
    service = ClientGrantService()
    service.ClientGrantRepository = repository

    approved = await service.approve_device("A2BC3456", user_id=17)

    assert approved
    repository.transition.assert_awaited_once_with(
        grant_id=4, expected_status="pending", status="approved", user_id=17
    )


@pytest.mark.asyncio
async def test_pkce_code_exchange_requires_matching_client_redirect_and_verifier():
    from src.modules.auth.client_grants.crypto import hash_secret

    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    now = datetime.now(timezone.utc)
    repository = AsyncMock()
    repository.get_by_secret_hash.return_value = type(
        "Grant",
        (),
        {
            "id": 6,
            "grant_type": "authorization_code",
            "client_id": "bahia-extension",
            "redirect_uri": "https://ext.chromiumapp.org/",
            "code_challenge": challenge,
            "status": "issued",
            "expires_at": now + timedelta(minutes=1),
            "user_id": 23,
        },
    )()
    repository.transition.return_value = True
    service = ClientGrantService()
    service.ClientGrantRepository = repository

    user_id = await service.consume_authorization_code(
        code="plain-code",
        client_id="bahia-extension",
        redirect_uri="https://ext.chromiumapp.org/",
        verifier=verifier,
    )

    assert user_id == 23
    repository.get_by_secret_hash.assert_awaited_once_with(hash_secret("plain-code"))
    repository.transition.assert_awaited_once_with(
        grant_id=6, expected_status="issued", status="consumed"
    )


@pytest.mark.asyncio
async def test_pkce_exchange_rejects_verifier_mismatch_without_consuming_code():
    from src.modules.auth.client_grants.crypto import hash_secret

    repository = AsyncMock()
    repository.get_by_secret_hash.return_value = type(
        "Grant",
        (),
        {
            "id": 6,
            "grant_type": "authorization_code",
            "client_id": "bahia-extension",
            "redirect_uri": "https://ext.chromiumapp.org/",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "status": "issued",
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=1),
            "user_id": 23,
        },
    )()
    service = ClientGrantService()
    service.ClientGrantRepository = repository

    user_id = await service.consume_authorization_code(
        code="plain-code",
        client_id="bahia-extension",
        redirect_uri="https://ext.chromiumapp.org/",
        verifier="wrong-verifier-that-is-long-enough-to-be-valid-123456789",
    )

    assert user_id is None
    repository.transition.assert_not_awaited()


@pytest.mark.asyncio
async def test_device_poll_returns_pending_and_records_poll_timestamp():
    from src.modules.auth.client_grants.crypto import hash_secret

    now = datetime.now(timezone.utc)
    repository = AsyncMock()
    repository.get_by_secret_hash.return_value = type(
        "Grant",
        (),
        {
            "id": 8,
            "grant_type": "device_code",
            "client_id": "bahia-cli",
            "status": "pending",
            "expires_at": now + timedelta(minutes=2),
            "last_poll_at": None,
            "interval_seconds": 5,
        },
    )()
    repository.record_poll.return_value = True
    service = ClientGrantService()
    service.ClientGrantRepository = repository

    status, user_id = await service.poll_device_code("opaque-code", "bahia-cli")

    assert (status, user_id) == ("authorization_pending", None)
    repository.get_by_secret_hash.assert_awaited_once_with(hash_secret("opaque-code"))
    repository.record_poll.assert_awaited_once()
