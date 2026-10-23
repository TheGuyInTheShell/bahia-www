from core.lib.decorators.injectable import injectable
from core.config.settings import settings
import time
from typing import Union
from loguru import logger
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_async_db
from src.consts.jwt import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    REFRESH_TOKEN_EXPIRE_MINUTES,
)

from core.lib.register.service import Service
from core.lib.decorators.repositories import Repositories

from .repository import AuthRepository
from .schemas import CreateUser, User
from .types import SessionInfo, TokenData

import bcrypt
from fastapi.security import OAuth2PasswordBearer
import jwt

import pyotp
import qrcode
import base64

from .exceptions import (
    handle_service_errors,
    handle_sync_errors,
    ServiceResult,
    AuthError,
    AuthenticationError,
    UserNotFoundError,
    UserAlreadyExistsError,
    TokenError,
    TokenExpiredError,
)


class PasswordHasher:
    def hash(self, password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def verify(self, plain_password: str, hashed_password: str) -> bool:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), hashed_password.encode("utf-8")
        )


@Repositories(AuthRepository)
class AuthService(Service):
    AuthRepository: AuthRepository
    hash_context = PasswordHasher()

    SECRET_KEY_JWT = settings.JWT_KEY.encode()
    USED_ALGORITHM = settings.JWT_ALG

    def generate_otp_secret(self) -> str:
        """Generates a random base32 formatted secret string."""
        return pyotp.random_base32()

    def verify_otp_code(self, secret: str, code: str) -> bool:
        """Verifies a TOTP code against the secret."""
        totp = pyotp.TOTP(secret)
        return totp.verify(code)

    def get_otp_provisioning_uri(
        self, secret: str, username: str, issuer_name: str = "FastAPI Template"
    ) -> str:
        """Generates the provisioning URI for the Authenticator app."""
        totp = pyotp.TOTP(secret)
        return totp.provisioning_uri(name=username, issuer_name=issuer_name)

    def generate_qr_code_base64(self, provisioning_uri: str) -> str:
        """Generates a QR code image encoded in base64."""
        import qrcode.image.svg
        from io import BytesIO

        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(provisioning_uri)
        qr.make(fit=True)

        # Use SVG factory to avoid PIL dependency
        factory = qrcode.image.svg.SvgPathImage
        img = qr.make_image(image_factory=factory)

        buffered = BytesIO()
        img.save(buffered)

        # Return SVG base64 data URI
        return "data:image/svg+xml;base64," + base64.b64encode(
            buffered.getvalue()
        ).decode("utf-8")

    @injectable
    async def get_user(
        self, username: str, db: AsyncSession = Depends(get_async_db)
    ):
        user = await self.AuthRepository.get_by_username(username)
        if user is None:
            raise UserNotFoundError(f"User {username} not found")
        return user

    @injectable
    @handle_service_errors
    async def get_user_by_id(
        self,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[User]:
        user = await self.AuthRepository.get_by_id(user_id)
        if user is None:
            raise UserNotFoundError(f"User {user_id} not found")
        return (
            User(
                uid=user.uid,
                id=user.id,
                username=user.username,
                email=user.email,
                full_name=user.full_name,
                role=user.role,
                otp_enabled=user.otp_enabled,
            ),
            None,
        )

    @handle_sync_errors
    def verify_password(
        self, plane_password: str, current_password: str
    ) -> ServiceResult[bool]:
        return (
            bcrypt.checkpw(
                plane_password.encode("utf-8"),
                current_password.encode("utf-8"),
            ),
            None,
        )

    @handle_service_errors
    async def authenticate_user(
        self, username: str, password: str
    ) -> ServiceResult[User]:
        user = await self.get_user(username)

        is_valid, error = self.verify_password(password, user.password)
        if error:
            return None, error
        if not is_valid:
            return None, AuthenticationError()

        user_schema = User(
            uid=user.uid,
            id=user.id,
            username=user.username,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            otp_enabled=user.otp_enabled,
        )
        return user_schema, None

    @handle_service_errors
    async def create_user(
        self, db: AsyncSession, user_data: CreateUser
    ) -> ServiceResult[User]:
        owner_role_id = await self.AuthRepository.create_owner_user(
            username=user_data.username,
            password_hash=self.hash_context.hash(user_data.password),
            email=user_data.email,
            full_name=user_data.full_name,
        )
        return owner_role_id, None

    @handle_sync_errors
    def create_token(
        self, data: dict, expires_time: Union[float, None] = None
    ) -> ServiceResult[str]:
        current_time = int(time.time())
        if expires_time is None:
            expires = current_time + (ACCESS_TOKEN_EXPIRE_MINUTES * 60)
        else:
            expires = current_time + int(expires_time)
        copy_user = data.copy()
        if "type" not in copy_user:
            copy_user["type"] = "access"
        copy_user.update({"exp": expires, "iat": current_time})
        token_jwt = jwt.encode(
            copy_user, key=self.SECRET_KEY_JWT, algorithm=self.USED_ALGORITHM
        )
        return token_jwt, None

    @handle_sync_errors
    def create_refresh_token(
        self, data: dict, expires_time: Union[float, None] = None
    ) -> ServiceResult[str]:
        current_time = int(time.time())
        if expires_time is None:
            expires = current_time + (REFRESH_TOKEN_EXPIRE_MINUTES * 60)
        else:
            expires = current_time + int(expires_time)
        copy_user = data.copy()
        copy_user.update({"exp": expires, "type": "refresh", "iat": current_time})
        token_jwt = jwt.encode(
            copy_user, key=self.SECRET_KEY_JWT, algorithm=self.USED_ALGORITHM
        )
        return token_jwt, None

    @handle_sync_errors
    def decode_token(self, token: str) -> ServiceResult[TokenData]:
        try:
            decode_cotent: dict = jwt.decode(
                token, key=self.SECRET_KEY_JWT, algorithms=[self.USED_ALGORITHM]
            )
        except jwt.ExpiredSignatureError:
            # PyJWT lanza antes que el check manual de exp de abajo: mapear a
            # el error de dominio (si no, handle_sync_errors lo envuelve como
            # SystemError genérico y se pierde la semántica de expiración).
            logger.warning("[decode_token] Token expired (ExpiredSignatureError)")
            raise TokenExpiredError()
        except Exception as e:
            logger.warning(f"[decode_token] EXC: {type(e).__name__}: {e}")
            raise
        exp_time = decode_cotent.get("exp", 0)
        current_time = time.time()
        is_valid_time = exp_time > current_time
        if not is_valid_time:
            raise TokenExpiredError()

        return TokenData(**decode_cotent), None

    @handle_sync_errors
    def session_info(
        self, access_token: str | None, has_refresh_cookie: bool = False
    ) -> ServiceResult[SessionInfo]:
        """Información temporal de la sesión abierta: claims + TTLs del JWT.

        No devuelve el token ( HttpOnly ); solo lo que el heartbeat necesita
        para programar el refresh y lo que la UI puede mostrar del usuario.
        """
        if not access_token:
            raise AuthenticationError("Missing access token")

        payload, error = self.decode_token(access_token)
        if error or not payload:
            raise error or TokenError("Empty payload")
        if getattr(payload, "type", "") != "access":
            raise TokenError("Invalid token type")

        now = int(time.time())
        exp = int(getattr(payload, "exp", 0) or 0)
        iat = int(getattr(payload, "iat", 0) or 0)

        return SessionInfo(
            sub=payload.sub,
            email=getattr(payload, "email", None),
            id=getattr(payload, "id", None),
            role=getattr(payload, "role", None),
            full_name=getattr(payload, "full_name", None),
            issued_at=iat or None,
            expires_at=exp or None,
            seconds_remaining=max(0, exp - now) if exp else 0,
            has_refresh_cookie=has_refresh_cookie,
        ), None

    @handle_sync_errors
    def refresh_tokens(self, refresh_token: str) -> ServiceResult[tuple[str, str]]:
        """Valida un refresh token y devuelve un nuevo par (access, refresh)."""
        payload, error = self.decode_token(refresh_token)
        if error:
            raise error
        if not payload or getattr(payload, "type", "") != "refresh":
            raise TokenError("Invalid token type")

        user_data = {
            "sub": payload.sub,
            "email": getattr(payload, "email", ""),
            "role": getattr(payload, "role", ""),
            "full_name": getattr(payload, "full_name", ""),
            "id": getattr(payload, "id", None),
        }

        new_access_token, err = self.create_token(data=user_data)
        if err or not new_access_token:
            raise err or TokenError("Failed to create access token")
            
        new_refresh_token, err = self.create_refresh_token(data=user_data)
        if err or not new_refresh_token:
            raise err or TokenError("Failed to create refresh token")
            
        return (new_access_token, new_refresh_token), None

    @injectable
    @handle_service_errors
    async def get_current_user(
        self,
        token: str = Depends(OAuth2PasswordBearer("auth/sign-in")),
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[User]:
        payload, error = self.decode_token(token)
        if error:
            return None, error
        if not payload:
            return None, TokenError("Empty payload")

        user = await self.AuthRepository.get_by_username(payload.sub)
        if not user:
            return None, UserNotFoundError()

        return (
            User(
                uid=user.uid,
                id=user.id,
                username=user.username,
                email=user.email,
                full_name=user.full_name,
                role=user.role,
                otp_enabled=user.otp_enabled,
            ),
            None,
        )
