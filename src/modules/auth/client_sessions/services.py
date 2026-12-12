import secrets
from datetime import datetime, timezone

from core.security.shield.socket import disconnect_session_sockets
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service
from src.api.auth.types import TokenResponse
from src.modules.auth.services import AuthService

from ..client_grants.crypto import hash_secret
from .repository import ClientSessionRepository
from .schemas import CreateClientSession


WEB_CLIENT_ID = "bahia-web"


@Repositories(ClientSessionRepository)
@Services(AuthService)
class ClientSessionService(Service):
    ClientSessionRepository: ClientSessionRepository
    AuthService: AuthService

    async def issue_tokens(
        self, user, client_id: str, scope: str | None = None
    ) -> TokenResponse:
        sid = secrets.token_urlsafe(32)
        claims = {
            "sub": user.username,
            "id": user.id,
            "email": user.email or "",
            "role": user.role or "",
            "full_name": user.full_name or "",
            "client_id": client_id,
            "sid": sid,
        }
        if scope:
            claims["scope"] = scope
        access_token, error = self.AuthService.create_token(data=claims)
        if error or not access_token:
            raise ValueError("Unable to issue access token")
        access_payload, error = self.AuthService.decode_token(access_token)
        if error or not access_payload:
            raise ValueError("Unable to decode issued access token")
        refresh_token, error = self.AuthService.create_refresh_token(data=claims)
        if error or not refresh_token:
            raise ValueError("Unable to issue refresh token")
        payload, error = self.AuthService.decode_token(refresh_token)
        if error or not payload:
            raise ValueError("Unable to decode issued refresh token")
        await self.ClientSessionRepository.create(
            data=CreateClientSession(
                sid=sid,
                client_id=client_id,
                user_id=user.id,
                refresh_hash=hash_secret(refresh_token),
                expires_at=self._expiry(payload),
            )
        )
        return TokenResponse(
            access_token=access_token,
            expires_in=self._seconds_until(access_payload),
            refresh_token=refresh_token,
        )

    async def rotate_tokens(
        self, refresh_token: str, client_id: str
    ) -> TokenResponse | None:
        payload, error = self.AuthService.decode_token(refresh_token)
        sid = getattr(payload, "sid", None) if payload else None
        if (
            error
            or not payload
            or not sid
            or getattr(payload, "type", "") != "refresh"
            or getattr(payload, "client_id", None) != client_id
        ):
            return None
        old_hash = hash_secret(refresh_token)
        session = await self.ClientSessionRepository.get_active_by_refresh_hash(old_hash)
        if (
            session is None
            or session.user_id != payload.id
            or getattr(session, "sid", None) != sid
        ):
            return None
        claims = {
            "sub": payload.sub,
            "id": payload.id,
            "email": getattr(payload, "email", "") or "",
            "role": getattr(payload, "role", "") or "",
            "full_name": getattr(payload, "full_name", "") or "",
            "client_id": client_id,
            "sid": sid,
        }
        scope = getattr(payload, "scope", None)
        if scope:
            claims["scope"] = scope
        access_token, error = self.AuthService.create_token(data=claims)
        if error or not access_token:
            return None
        new_refresh_token, error = self.AuthService.create_refresh_token(data=claims)
        if error or not new_refresh_token:
            return None
        access_payload, error = self.AuthService.decode_token(access_token)
        refresh_payload, refresh_error = self.AuthService.decode_token(new_refresh_token)
        if error or refresh_error or not access_payload or not refresh_payload:
            return None
        rotated = await self.ClientSessionRepository.rotate(
            old_refresh_hash=old_hash,
            new_refresh_hash=hash_secret(new_refresh_token),
            expires_at=self._expiry(refresh_payload),
        )
        if not rotated:
            return None
        return TokenResponse(
            access_token=access_token,
            expires_in=self._seconds_until(access_payload),
            refresh_token=new_refresh_token,
        )

    @staticmethod
    def _expiry(payload) -> datetime:
        """Fecha de expiración declarada por el token."""
        exp = getattr(payload, "exp", None)
        if exp is None:
            raise ValueError("The token has no expiration.")
        return datetime.fromtimestamp(exp, tz=timezone.utc)

    @staticmethod
    def _seconds_until(payload) -> int:
        """Segundos de vida restantes, nunca menos de uno."""
        exp = getattr(payload, "exp", None)
        if exp is None:
            raise ValueError("The token has no expiration.")
        return max(1, int(exp - datetime.now(timezone.utc).timestamp()))

    async def is_active(self, sid: str | None) -> bool:
        """Whether the server-side session still authorizes its tokens."""
        if not sid:
            return False
        session = await self.ClientSessionRepository.get_active_by_sid(
            sid, now=datetime.now(timezone.utc)
        )
        return session is not None

    async def revoke_session(self, sid: str | None) -> bool:
        """Revoca una sesión por id y cierra sus sockets."""
        if not sid:
            return False
        changed = await self.ClientSessionRepository.revoke_by_sid(
            sid, now=datetime.now(timezone.utc)
        )
        if changed:
            await disconnect_session_sockets(sid)
        return changed

    async def revoke_client_sessions(self, client_id: str) -> int:
        """Revoca todas las sesiones emitidas a un cliente OAuth."""
        return await self.ClientSessionRepository.revoke_by_client_id(
            client_id, now=datetime.now(timezone.utc)
        )

    async def revoke(self, token: str, client_id: str) -> bool:
        payload, error = self.AuthService.decode_token(token)
        if (
            error
            or not payload
            or getattr(payload, "type", "") not in {"access", "refresh"}
            or getattr(payload, "client_id", None) != client_id
        ):
            return False
        return await self.revoke_session(getattr(payload, "sid", None))
