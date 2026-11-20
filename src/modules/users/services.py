from typing import Sequence

from fastapi import Request
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.register.service import Service
from core.lib.decorators.services import Services
from core.lib.decorators.repositories import Repositories
from core.database import get_async_db
from fastapi.security import OAuth2PasswordBearer
from core.lib.decorators.injectable import injectable

from .schemas import User as UserSchema, OTPSetupResponse
from .repository import UsersRepository
from ..auth.services import AuthService
from ..auth.client_sessions.services import ClientSessionService
from ..auth.tokens import extract_access_token
from ..roles.services import RolesService
from ..options.services import OptionsService
from ..auth.exceptions import (
    AuthenticationRequiredError,
    TokenError,
    AuthError,
    UserNotFoundError,
)
from core.lib.decorators.exceptions import handle_service_errors, ServiceResult


@Services(AuthService, RolesService, OptionsService, ClientSessionService)
@Repositories(UsersRepository)
class UsersService(Service):
    AuthService: AuthService
    RolesService: RolesService
    OptionsService: OptionsService
    ClientSessionService: ClientSessionService
    UsersRepository: UsersRepository

    @injectable
    @handle_service_errors
    async def get_current_user_app(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        """
        Obtiene el usuario actual desde el token JWT de la request.
        """
        auth_header = request.cookies.get("access_token")
        if not auth_header:
            return None, None

        payload, error = self.AuthService.decode_token(auth_header)
        if error or not payload:
            return None, TokenError("Token inválido")
        if not await self.ClientSessionService.is_active(
            getattr(payload, "sid", None)
        ):
            return None, AuthenticationRequiredError()

        user = await self.UsersRepository.get_by_username(payload.sub)
        if not user:
            return None, UserNotFoundError()

        return user, None

    @injectable
    @handle_service_errors
    async def get_current_user_api(
        self,
        token: str = Depends(OAuth2PasswordBearer("auth/sign-in")),
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        """
        Obtiene el usuario actual desde el token JWT de la request.
        """
        # Decodificar el token JWT
        payload, error = self.AuthService.decode_token(token)
        if error or not payload:
            return None, TokenError("Token inválido")
        if not await self.ClientSessionService.is_active(
            getattr(payload, "sid", None)
        ):
            return None, AuthenticationRequiredError()

        user = await self.UsersRepository.get_by_username(payload.sub)
        if not user:
            return None, UserNotFoundError()

        return user, None

    @injectable
    @handle_service_errors
    async def get_current_user_id(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[int]:
        """Identifier of the authenticated User of an HTTP request.

        The server never accepts a user identifier coming from the request
        body. A missing or invalid session is a domain error, so the caller
        renders it with the same error contract as any other failure.
        """
        token = extract_access_token(request)
        if not token:
            return None, AuthenticationRequiredError()

        user, error = await self.get_current_user_api(token=token, db=db)
        if error or user is None or user.id is None:
            return None, AuthenticationRequiredError()

        return int(user.id), None

    @injectable
    @handle_service_errors
    async def create_owner(
        self,
        username: str,
        password: str,
        email: str,
        full_name: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        """
        Crea el primer usuario owner del sistema y marca la inicialización como lista.
        """
        # 1. Obtener rol owner
        role, error = await self.RolesService.get_role_by_name("owner")
        if error or not role:
            # Si no existe, intentamos buscar Admin o usamos el ID 1 como fallback si es necesario,
            # pero lo ideal es que el rol Owner esté pre-creado.
            role, error = await self.RolesService.get_role_by_name("admin")
            if error or not role:
                return None, AuthError("Owner role not found in system")

        # 2. Hashear password
        hashed_password = self.AuthService.hash_context.hash(password)

        # 3. Crear usuario
        new_user = await self.UsersRepository.create_owner_user(
            username=username,
            password_hash=hashed_password,
            email=email,
            full_name=full_name,
            role_ref=role.id,
        )

        # 4. Crear opción de sistema
        await self.OptionsService.create_options(
            context="system_init", name="owner_signup", value="ready"
        )

        return new_user, None


    @injectable
    @handle_service_errors
    async def get_by_id(
        self,
        user_id: int | str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        """
        Obtiene el usuario por ID.
        """
        user = await self.UsersRepository.get_by_id(user_id)
        if not user:
            return None, UserNotFoundError()

        return user, None

    @injectable
    @handle_service_errors
    async def update_profile(
        self,
        user_id: int,
        full_name: str,
        email: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        updated = await self.UsersRepository.update(user_id, full_name=full_name, email=email)
        if not updated:
            return None, UserNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def update_username(
        self,
        user_id: int,
        new_username: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        existing = await self.UsersRepository.get_by_username(new_username)
        if existing and existing.id != user_id:
            return None, AuthError("Username already in use")

        updated = await self.UsersRepository.update(user_id, username=new_username)
        if not updated:
            return None, UserNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        user_schema = await self.UsersRepository.get_by_id(user_id)
        if not user_schema:
            return None, UserNotFoundError()

        from ..auth.repository import AuthRepository
        auth_repo = AuthRepository()
        auth_user = await auth_repo.get_by_username(user_schema.username)
        if auth_user is None:
            return None, UserNotFoundError()

        is_valid, _ = self.AuthService.verify_password(current_password, auth_user.password)
        if not is_valid:
            return None, AuthError("Current password is incorrect")

        hashed = self.AuthService.hash_context.hash(new_password)
        await self.UsersRepository.update_password(user_id, hashed)
        return None, None

    @injectable
    @handle_service_errors
    async def setup_otp(
        self,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OTPSetupResponse]:
        user = await self.UsersRepository.get_by_id(user_id)
        if not user:
            return None, UserNotFoundError()

        secret = self.AuthService.generate_otp_secret()
        await self.UsersRepository.set_otp_secret(user_id, secret)

        uri = self.AuthService.get_otp_provisioning_uri(secret, user.username)
        qr = self.AuthService.generate_qr_code_base64(uri)

        return OTPSetupResponse(secret=secret, provisioning_uri=uri, qr_svg=qr), None

    @injectable
    @handle_service_errors
    async def confirm_otp(
        self,
        user_id: int,
        code: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        user = await self.UsersRepository.get_by_id(user_id)
        if not user:
            return None, UserNotFoundError()
        secret = await self.UsersRepository.get_otp_secret(user_id)
        if not secret:
            return None, AuthError("2FA setup not initiated")

        if not self.AuthService.verify_otp_code(secret, code):
            return None, AuthError("Invalid OTP code")

        await self.UsersRepository.set_otp_enabled(user_id, True)
        return None, None

    @injectable
    @handle_service_errors
    async def disable_otp(
        self,
        user_id: int,
        password: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        from ..auth.repository import AuthRepository
        auth_repo = AuthRepository()
        user = await self.UsersRepository.get_by_id(user_id)
        if not user:
            return None, UserNotFoundError()
        auth_user = await auth_repo.get_by_username(user.username)
        if auth_user is None:
            return None, UserNotFoundError()

        is_valid, _ = self.AuthService.verify_password(password, auth_user.password)
        if not is_valid:
            return None, AuthError("Password is incorrect")

        await self.UsersRepository.set_otp_enabled(user_id, False)
        return None, None

    # ── Admin methods ──

    @injectable
    @handle_service_errors
    async def get_by_ids(
        self,
        user_ids: Sequence[int],
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[UserSchema]]:
        """
        Obtiene varios usuarios por su identificador en una sola consulta.
        """
        users = await self.UsersRepository.get_by_ids(user_ids, db=db)
        return users, None

    @injectable
    @handle_service_errors
    async def list_users(
        self,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[UserSchema]]:
        users, total = await self.UsersRepository.list_users(page=page, page_size=page_size, search=search)
        return users, None

    @injectable
    @handle_service_errors
    async def admin_create_user(
        self,
        admin_id: int,
        username: str,
        email: str,
        full_name: str,
        password: str,
        role_ref: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        existing = await self.UsersRepository.get_by_username(username)
        if existing:
            return None, AuthError("Username already in use")

        hashed = self.AuthService.hash_context.hash(password)
        user = await self.UsersRepository.create_user(
            username=username, email=email, full_name=full_name,
            password_hash=hashed, role_ref=role_ref,
        )
        return user, None

    @injectable
    @handle_service_errors
    async def admin_update_user(
        self,
        admin_id: int,
        target_user_id: int,
        full_name: str | None = None,
        email: str | None = None,
        role_ref: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[UserSchema]:
        target = await self.UsersRepository.get_by_id(target_user_id)
        if not target:
            return None, UserNotFoundError()

        admin_role, _ = await self.RolesService.get_role_by_id(admin_id)
        target_role, _ = await self.RolesService.get_role_by_id(target.role)
        if admin_role and target_role:
            if admin_role.name != "owner" and target_role.name in ("owner", "admin"):
                return None, AuthError("Insufficient permissions: only owner can manage admins")

        fields = {}
        if full_name is not None:
            fields["full_name"] = full_name
        if email is not None:
            fields["email"] = email
        if role_ref is not None:
            fields["role_ref"] = role_ref

        updated = await self.UsersRepository.update(target_user_id, **fields, db=db)
        if not updated:
            return None, UserNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def admin_deactivate(
        self,
        admin_id: int,
        target_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        if admin_id == target_user_id:
            return None, AuthError("Cannot deactivate your own account")

        admin = await self.UsersRepository.get_by_id(admin_id)
        target = await self.UsersRepository.get_by_id(target_user_id)
        if not admin or not target:
            return None, UserNotFoundError()

        admin_role, _ = await self.RolesService.get_role_by_id(admin.role)
        target_role, _ = await self.RolesService.get_role_by_id(target.role)

        # Check hierarchy
        if admin_role and target_role:
            if admin_role.name != "owner" and target_role.name in ("owner", "admin"):
                return None, AuthError("Insufficient permissions: only owner can deactivate admins")

        # Protect last owner
        if target_role and target_role.name == "owner":
            all_users, _ = await self.UsersRepository.list_users(page=1, page_size=999)
            active_owners = [
                u for u in all_users
                if u.role == target_role.id and u.id != target_user_id
            ]
            if not active_owners:
                return None, AuthError("Cannot deactivate the last active owner")

        await self.UsersRepository.deactivate(target_user_id)
        return None, None

    @injectable
    @handle_service_errors
    async def admin_reactivate(
        self,
        target_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[None]:
        await self.UsersRepository.reactivate(target_user_id)
        return None, None

    @injectable
    @handle_service_errors
    async def admin_reset_password(
        self,
        admin_id: int,
        target_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[str]:
        target = await self.UsersRepository.get_by_id(target_user_id)
        if not target:
            return None, UserNotFoundError()

        import secrets
        import string
        alphabet = string.ascii_letters + string.digits
        temp_password = "".join(secrets.choice(alphabet) for _ in range(12))

        hashed = self.AuthService.hash_context.hash(temp_password)
        await self.UsersRepository.update_password(target_user_id, hashed)
        await self.UsersRepository.set_must_change_password(target_user_id, True)

        return temp_password, None