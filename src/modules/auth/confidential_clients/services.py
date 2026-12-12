import secrets

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service
from src.modules.auth.client_sessions.services import ClientSessionService
from src.modules.auth.confidential_clients.crypto import (
    decrypt_client_secret,
    encrypt_client_secret,
)
from src.modules.auth.confidential_clients.repository import (
    ConfidentialOAuthClientRepository,
)
from src.modules.auth.confidential_clients.schemas import (
    ConfidentialOAuthClientData,
    CreatedOAuthClientProfile,
    OAuthClientCredentials,
    OAuthClientProfile,
    OAuthProvider,
    OAuthTokenAuthMethod,
)
from src.modules.auth.exceptions import (
    OAuthClientProfileError,
    OAuthClientProfileNotFoundError,
)
from src.modules.auth.oauth_clients import safe_oauth_redirect_uri


def _validate_profile(name: str, redirect_uris: list[str]) -> None:
    if not name.strip() or len(name) > 100:
        raise OAuthClientProfileError("Name must contain 1 to 100 characters.")
    if not 1 <= len(redirect_uris) <= 20 or not all(
        safe_oauth_redirect_uri(uri) for uri in redirect_uris
    ):
        raise OAuthClientProfileError("Redirect URIs must be valid exact HTTPS or loopback URLs.")
    if len(set(redirect_uris)) != len(redirect_uris):
        raise OAuthClientProfileError("Redirect URIs must be unique.")


@Repositories(ConfidentialOAuthClientRepository)
@Services(ClientSessionService)
class ConfidentialOAuthClientService(Service):
    ConfidentialOAuthClientRepository: ConfidentialOAuthClientRepository
    ClientSessionService: ClientSessionService

    @handle_service_errors
    async def list_profiles(self) -> ServiceResult[list[OAuthClientProfile]]:
        rows = await self.ConfidentialOAuthClientRepository.list_profiles()
        return [
            OAuthClientProfile(
                provider=row.provider,
                name=row.name,
                client_id=row.client_id,
                redirect_uris=row.redirect_uris,
                token_endpoint_auth_method=row.token_endpoint_auth_method,
            )
            for row in rows
        ], None

    @handle_service_errors
    async def create_profile(
        self,
        provider: OAuthProvider,
        name: str,
        redirect_uris: list[str],
        token_endpoint_auth_method: OAuthTokenAuthMethod,
    ) -> ServiceResult[CreatedOAuthClientProfile]:
        _validate_profile(name, redirect_uris)
        client_id = f"bahia-{provider}-{secrets.token_urlsafe(18)}"
        client_secret = secrets.token_urlsafe(48)
        row = await self.ConfidentialOAuthClientRepository.create(
            ConfidentialOAuthClientData(
                provider=provider,
                name=name.strip(),
                client_id=client_id,
                encrypted_secret=encrypt_client_secret(client_secret),
                redirect_uris=redirect_uris,
                token_endpoint_auth_method=token_endpoint_auth_method,
            )
        )
        return CreatedOAuthClientProfile(
            provider=row.provider,
            name=row.name,
            client_id=row.client_id,
            client_secret=client_secret,
            redirect_uris=row.redirect_uris,
            token_endpoint_auth_method=row.token_endpoint_auth_method,
        ), None

    @handle_service_errors
    async def get_credentials(
        self, client_id: str
    ) -> ServiceResult[OAuthClientCredentials]:
        row = await self.ConfidentialOAuthClientRepository.get_by_client_id(client_id)
        if row is None:
            return None, None
        return OAuthClientCredentials(
            client_id=row.client_id,
            redirect_uris=row.redirect_uris,
            token_endpoint_auth_method=row.token_endpoint_auth_method,
            client_secret=decrypt_client_secret(row.encrypted_secret),
        ), None

    @handle_service_errors
    async def update_profile(
        self,
        client_id: str,
        name: str,
        redirect_uris: list[str],
        token_endpoint_auth_method: OAuthTokenAuthMethod,
    ) -> ServiceResult[OAuthClientProfile]:
        _validate_profile(name, redirect_uris)
        existing = await self.ConfidentialOAuthClientRepository.get_by_client_id(
            client_id
        )
        if existing is None:
            return None, OAuthClientProfileNotFoundError()
        await self.ClientSessionService.revoke_client_sessions(client_id)
        row = await self.ConfidentialOAuthClientRepository.update(
            client_id,
            name=name.strip(),
            redirect_uris=redirect_uris,
            token_endpoint_auth_method=token_endpoint_auth_method,
        )
        if row is None:
            return None, OAuthClientProfileNotFoundError()
        return OAuthClientProfile(
            provider=row.provider,
            name=row.name,
            client_id=row.client_id,
            redirect_uris=row.redirect_uris,
            token_endpoint_auth_method=row.token_endpoint_auth_method,
        ), None

    @handle_service_errors
    async def delete_profile(self, client_id: str) -> ServiceResult[bool]:
        existing = await self.ConfidentialOAuthClientRepository.get_by_client_id(
            client_id
        )
        if existing is None:
            return None, OAuthClientProfileNotFoundError()
        await self.ClientSessionService.revoke_client_sessions(client_id)
        deleted = await self.ConfidentialOAuthClientRepository.delete(client_id)
        if not deleted:
            return None, OAuthClientProfileNotFoundError()
        return True, None
