from datetime import datetime, timedelta, timezone

from core.config.settings import settings
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service
from .crypto import (
    create_device_code,
    create_user_code,
    hash_secret,
    verify_pkce_s256,
)
from .repository import ClientGrantRepository
from .schemas import CreateClientGrant, DeviceGrantResponse


@Repositories(ClientGrantRepository)
class ClientGrantService(Service):
    ClientGrantRepository: ClientGrantRepository

    async def create_authorization_code(
        self,
        client_id: str,
        user_id: int,
        redirect_uri: str,
        code_challenge: str,
    ) -> str:
        code = create_device_code()
        await self.ClientGrantRepository.create(
            data=CreateClientGrant(
                grant_type="authorization_code",
                client_id=client_id,
                secret_hash=hash_secret(code),
                user_id=user_id,
                redirect_uri=redirect_uri,
                code_challenge=code_challenge,
                status="issued",
                expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
        )
        return code

    async def consume_authorization_code(
        self,
        code: str,
        client_id: str,
        redirect_uri: str,
        verifier: str,
    ) -> int | None:
        grant = await self.ClientGrantRepository.get_by_secret_hash(hash_secret(code))
        if (
            grant is None
            or grant.grant_type != "authorization_code"
            or grant.client_id != client_id
            or grant.redirect_uri != redirect_uri
            or grant.status != "issued"
            or grant.user_id is None
            or _is_expired(grant.expires_at)
            or not verify_pkce_s256(verifier, grant.code_challenge or "")
        ):
            return None
        consumed = await self.ClientGrantRepository.transition(
            grant_id=grant.id,
            expected_status="issued",
            status="consumed",
        )
        return grant.user_id if consumed else None

    async def create_device_authorization(
        self, client_id: str
    ) -> DeviceGrantResponse:
        device_code = create_device_code()
        user_code = create_user_code()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
        verify_uri = f"{settings.URL.rstrip('/')}/api/v1/auth/device/verify"
        await self.ClientGrantRepository.create(
            data=CreateClientGrant(
                grant_type="device_code",
                client_id=client_id,
                secret_hash=hash_secret(device_code),
                user_code_hash=hash_secret(user_code),
                status="pending",
                expires_at=expires_at,
                interval_seconds=5,
            )
        )
        return DeviceGrantResponse(
            device_code=device_code,
            user_code=user_code,
            verification_uri=verify_uri,
            verification_uri_complete=f"{verify_uri}?user_code={user_code}",
            expires_in=600,
            interval=5,
        )

    async def approve_device(self, user_code: str, user_id: int) -> bool:
        grant = await self.ClientGrantRepository.get_by_user_code_hash(
            hash_secret(user_code.strip().upper())
        )
        if (
            grant is None
            or grant.grant_type != "device_code"
            or grant.status != "pending"
            or _is_expired(grant.expires_at)
        ):
            return False
        return await self.ClientGrantRepository.transition(
            grant_id=grant.id,
            expected_status="pending",
            status="approved",
            user_id=user_id,
        )

    async def deny_device(self, user_code: str, user_id: int) -> bool:
        grant = await self.ClientGrantRepository.get_by_user_code_hash(
            hash_secret(user_code.strip().upper())
        )
        if (
            grant is None
            or grant.grant_type != "device_code"
            or grant.status != "pending"
            or _is_expired(grant.expires_at)
        ):
            return False
        return await self.ClientGrantRepository.transition(
            grant_id=grant.id,
            expected_status="pending",
            status="denied",
            user_id=user_id,
        )

    async def poll_device_code(
        self, device_code: str, client_id: str
    ) -> tuple[str, int | None]:
        grant = await self.ClientGrantRepository.get_by_secret_hash(
            hash_secret(device_code)
        )
        if (
            grant is None
            or grant.grant_type != "device_code"
            or grant.client_id != client_id
        ):
            return "expired_token", None
        if _is_expired(grant.expires_at):
            if grant.status in {"pending", "approved"}:
                await self.ClientGrantRepository.transition(
                    grant_id=grant.id,
                    expected_status=grant.status,
                    status="expired",
                )
            return "expired_token", None
        if grant.status == "denied":
            return "access_denied", None
        if grant.status == "consumed":
            return "expired_token", None
        if grant.status not in {"pending", "approved"}:
            return "expired_token", None

        now = datetime.now(timezone.utc)
        last_poll = grant.last_poll_at
        if last_poll is not None:
            if last_poll.tzinfo is None:
                last_poll = last_poll.replace(tzinfo=timezone.utc)
            if (now - last_poll).total_seconds() < grant.interval_seconds:
                await self.ClientGrantRepository.increase_poll_interval(grant.id)
                return "slow_down", None
        recorded = await self.ClientGrantRepository.record_poll(
            grant_id=grant.id,
            expected_last_poll_at=grant.last_poll_at,
            now=now,
        )
        if not recorded:
            return "slow_down", None
        if grant.status == "pending":
            return "authorization_pending", None
        consumed = await self.ClientGrantRepository.transition(
            grant_id=grant.id,
            expected_status="approved",
            status="consumed",
        )
        if not consumed:
            return "authorization_pending", None
        return "approved", grant.user_id


def _is_expired(expires_at: datetime) -> bool:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= datetime.now(timezone.utc)
