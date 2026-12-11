from typing import Optional, Any, Tuple
from loguru import logger

from core.lib.decorators import Services
from src.modules.permissions.services import PermissionsService
from src.modules.auth.services import AuthService
from src.modules.auth.client_sessions.services import ClientSessionService
from core.security.shield.provider import ResolverProvider, BasicResolverProvider
from core.security.shield.shield import Shield
from fastapi import HTTPException, Request, status
from core.lib.dependencies.cache import get_cache
from core.security.shield.socket import (
    SocketContext,
    SocketResolverProvider,
    access_token_from_socket,
)
from src.modules.options.services import OptionsService
from core.config.settings import settings
from src.modules.auth.oauth_clients import is_mcp_oauth_client


@Services(PermissionsService, AuthService, ClientSessionService)
class AuthShieldApi(ResolverProvider):
    PermissionsService: PermissionsService
    AuthService: AuthService
    ClientSessionService: ClientSessionService
    strict_authentication = False

    async def resolve(
        self,
        name: str,
        type_str: str,
        action: str,
        context: str,
        scopes: Tuple[str] | None,
        request: Optional[Request] = None,
        **kwargs: Any,
    ):
        try:
            if settings.MODE == "DEVELOPMENT" and not self.strict_authentication:
                if request:
                    auth_source = request.headers.get("Authorization", "")
                    if auth_source.lower().startswith("bearer "):
                        payload, _ = self.AuthService.decode_token(
                            auth_source.split(" ", 1)[1]
                        )
                        if (
                            payload
                            and (
                                is_mcp_oauth_client(
                                    getattr(payload, "client_id", None)
                                )
                                or bool(getattr(payload, "scope", None))
                            )
                            and context != "MCP"
                        ):
                            raise HTTPException(
                                status_code=403,
                                detail="This token is restricted to MCP resources",
                            )
                return True
            if not request:
                raise HTTPException(
                    status_code=401, detail="Request context is missing"
                )

            auth_source = request.headers.get("Authorization") or request.cookies.get(
                "access_token"
            )
            if not auth_source:
                raise HTTPException(status_code=401, detail="Missing or invalid token")

            token = (
                auth_source.split(" ")[1]
                if auth_source.lower().startswith("bearer ")
                else auth_source
            )
            payload, error = self.AuthService.decode_token(token)
            if error or not payload:
                raise HTTPException(status_code=401, detail="Invalid token")

            if payload.type != "access":
                raise HTTPException(status_code=401, detail="Invalid token type")
            if (
                is_mcp_oauth_client(getattr(payload, "client_id", None))
                or bool(getattr(payload, "scope", None))
            ):
                if context != "MCP":
                    raise HTTPException(
                        status_code=403,
                        detail="This token is restricted to MCP resources",
                    )
            if not await self.ClientSessionService.is_active(
                getattr(payload, "sid", None)
            ):
                raise HTTPException(
                    status_code=401, detail="Session expired or revoked"
                )
            if not payload.role:
                raise HTTPException(status_code=403, detail="Role not defined in token")

            if context == "MCP":
                # MCP tools are available to every authenticated user. The role
                # is carried only so each Knowledge operation can enforce its
                # current area grants independently.
                if payload.id is None:
                    raise HTTPException(
                        status_code=401, detail="Authenticated user is invalid"
                    )
                try:
                    user_id = int(payload.id)
                except (TypeError, ValueError):
                    raise HTTPException(
                        status_code=401, detail="Authenticated user is invalid"
                    ) from None
                current_user, user_error = await self.AuthService.get_user_by_id(
                    user_id
                )
                if user_error or current_user is None:
                    raise HTTPException(status_code=401, detail="User not found")
                try:
                    request.state.mcp_role_id = int(current_user.role)
                except (TypeError, ValueError):
                    raise HTTPException(
                        status_code=403, detail="Role not defined for user"
                    ) from None
                request.state.mcp_user_id = user_id
                return True

            permission_cache_key = f"shield:perm:{context}:{type_str}:{action}:{name}"
            cache = await get_cache(request)
            perm_id = await cache.get(permission_cache_key)

            if perm_id is None:
                permission = await self.PermissionsService.get_permission(
                    name, context, action, type_str
                )
                if not permission:
                    raise HTTPException(
                        status_code=403,
                        detail=f"No tienes el permiso requerido: {name} (acción: {action})",
                    )
                perm_id = permission.id
                await cache.set(permission_cache_key, perm_id, 3600)  # 1 hour

            access_cache_key = f"shield:access:{payload.role}:{perm_id}"
            has_permission = await cache.get(access_cache_key)

            if has_permission is None:
                has_permission = (
                    await self.PermissionsService.check_role_has_permission(
                        int(payload.role), perm_id
                    )
                )
                await cache.set(access_cache_key, has_permission, 600)  # 10 minutes

            if not has_permission:
                raise HTTPException(
                    status_code=403,
                    detail=f"No tienes el permiso requerido: {name} (acción: {action})",
                )
            logger.info(f"[AuthShieldApp] PASS: {name}")
            return True
        except HTTPException:
            raise
        except Exception as e:
            # Re-raise unexpected exceptions to let FastAPI handle them (usually 500)
            # instead of masking them as 403.
            logger.error(f"[AuthShield] Unexpected error during resolution: {str(e)}")
            raise e


class AuthShieldMCP(AuthShieldApi):
    """MCP tools require an active Bahía session; areas are checked per operation."""

    strict_authentication = True


@Services(PermissionsService, AuthService, ClientSessionService)
class AuthShieldApp(ResolverProvider):
    PermissionsService: PermissionsService
    AuthService: AuthService
    ClientSessionService: ClientSessionService

    async def resolve(
        self,
        name: str,
        type_str: str,
        action: str,
        context: str,
        scopes: Tuple[str] | None,
        request: Optional[Request] = None,
        **kwargs: Any,
    ):
        try:
            logger.info(f"[AuthShieldApp] resolve: name={name} ctx={context} type={type_str} action={action}")

            if settings.MODE == "DEVELOPMENT":
                return True

            if not request:
                raise HTTPException(
                    status_code=status.HTTP_302_FOUND,
                    detail="Invalid request",
                    headers={"Location": "/sign/in"},
                )

            logger.info(f"[AuthShieldApp] request=OK")

            auth_header = request.cookies.get("access_token")
            # SECURITY: nunca loguear el valor del cookie (replay hasta expiración).
            logger.info(
                f"[AuthShieldApp] cookies={sorted(request.cookies)} | "
                f"access_token={'presente' if auth_header else 'ausente'}"
            )

            if not auth_header:
                raise HTTPException(
                    status_code=status.HTTP_302_FOUND,
                    detail="Invalid request",
                    headers={"Location": "/sign/in"},
                )

            payload, error = self.AuthService.decode_token(auth_header)
            if error or not payload or payload.type != "access" or not payload.role:
                reason = (
                    f"decode_error={error!r}" if error else
                    "payload vacío" if not payload else
                    f"type={payload.type!r}" if payload.type != "access" else
                    f"role={payload.role!r}"
                )
                logger.warning(f"[AuthShieldApp] token rechazado: {reason}")
                secure_flag = "; Secure" if settings.MODE != "DEVELOPMENT" else ""
                raise HTTPException(
                    status_code=status.HTTP_302_FOUND,
                    detail="Invalid request",
                    headers={
                        "Location": "/sign/in",
                        "Set-Cookie": f"access_token=; Path=/; HttpOnly{secure_flag}; SameSite=Lax",
                    },
                )

            if not await self.ClientSessionService.is_active(
                getattr(payload, "sid", None)
            ):
                logger.warning("[AuthShieldApp] sesión revocada o expirada")
                secure_flag = "; Secure" if settings.MODE != "DEVELOPMENT" else ""
                raise HTTPException(
                    status_code=status.HTTP_302_FOUND,
                    detail="Invalid request",
                    headers={
                        "Location": "/sign/in",
                        "Set-Cookie": f"access_token=; Path=/; HttpOnly{secure_flag}; SameSite=Lax",
                    },
                )
            

            permission_cache_key = f"shield:perm:{context}:{type_str}:{action}:{name}"
            cache = await get_cache(request)
            perm_id = await cache.get(permission_cache_key)

            if perm_id is None:
                permission = await self.PermissionsService.get_permission(
                    name, context, action, type_str
                )

                if not permission:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="No tienes el permiso requerido",
                    )
                perm_id = permission.id
                await cache.set(permission_cache_key, perm_id, 3600)  # 1 hour

            access_cache_key = f"shield:access:{payload.role}:{perm_id}"
            has_permission = await cache.get(access_cache_key)

            if has_permission is None:
                has_permission = (
                    await self.PermissionsService.check_role_has_permission(
                        int(payload.role), perm_id
                    )
                )
                await cache.set(access_cache_key, has_permission, 60)  # 1 minutes

            if not has_permission:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="No tienes el permiso requerido",
                )

            return True
        except HTTPException as he:
            if he.status_code == 302:
                raise he
            logger.warning(f"[AuthShieldApp] HTTP {he.status_code}: {he.detail}")
            secure_flag = "; Secure" if settings.MODE != "DEVELOPMENT" else ""
            raise HTTPException(
                status_code=status.HTTP_302_FOUND,
                detail="Invalid request",
                headers={
                    "Location": "/sign/in",
                    "Set-Cookie": f"access_token=; Path=/; HttpOnly{secure_flag}; SameSite=Lax",
                },
            )
        except Exception as e:
            logger.exception(f"[AuthShieldApp] resolve crash: {type(e).__name__}: {e}")
            secure_flag = "; Secure" if settings.MODE != "DEVELOPMENT" else ""
            raise HTTPException(
                status_code=status.HTTP_302_FOUND,
                detail="Invalid request",
                headers={
                    "Location": "/sign/in",
                    "Set-Cookie": f"access_token=; Path=/; HttpOnly{secure_flag}; SameSite=Lax",
                },
            )


@Services(OptionsService)
class SysInitShield(ResolverProvider):

    OptionsService: OptionsService

    async def resolve(
        self,
        name: str,
        type_str: str,
        action: str,
        context: str,
        scopes: Tuple[str] | None,
        request: Optional[Request] = None,
        **kwargs: Any,
    ) -> bool:

        if settings.MODE == "DEVELOPMENT":
            return True

        if not request:
            return True

        # Use caching for system initialization check
        cache = await get_cache(request)
        sys_init_key = "shield:sys_init:ready"
        is_ready = await cache.get(sys_init_key)

        if is_ready is None:
            is_ready = await self.OptionsService.get_option(
                "system_init", "owner_signup", "ready"
            )
            if is_ready:
                await cache.set(sys_init_key, True, 3600)  # Ready = 1 hour
            else:
                await cache.set(sys_init_key, False, 60)  # Not ready = 1 minute

        if is_ready:
            headers = {"Location": "/sign/in"}
            if request.headers.get("hx-request"):
                headers["HX-Redirect"] = "/sign/in"

            raise HTTPException(status_code=303, headers=headers)

        return True


class SignInShield(BasicResolverProvider):
    async def resolve(
        self,
        request: Request,
    ) -> bool:
        if settings.MODE == "DEVELOPMENT":
            return True

        auth_header = request.cookies.get("access_token")
        if auth_header:
            headers = {"Location": "/home"}
            if request.headers.get("hx-request"):
                headers["HX-Redirect"] = "/home"
            raise HTTPException(status_code=303, headers=headers)

        return True


# ---------------------------------------------------------------------------
# Socket resolver (spec 013)
# ---------------------------------------------------------------------------


@Services(PermissionsService, AuthService, ClientSessionService)
class AuthSocketShield(SocketResolverProvider):
    """Resuelve permisos type='socket' sobre conexiones y eventos.

    - action="connection": decodifica el JWT del handshake y almacena los
      claims en ctx.claims (el guard los bindea a la sesión). Sin BD.
    - otros actions: valida el enlace rol↔permiso con caché en proceso
      (perm 1h · access 60s). Swap a Redis cuando haya multi-proceso.
    """

    AuthService: AuthService
    PermissionsService: PermissionsService
    ClientSessionService: ClientSessionService

    _cache: dict[str, tuple[Any, float]] = {}

    @classmethod
    async def _cached(cls, key: str, ttl_seconds: int, resolve) -> Any:
        import time as _time

        hit = cls._cache.get(key)
        now = _time.monotonic()
        if hit and hit[1] > now:
            return hit[0]
        value = await resolve()
        cls._cache[key] = (value, now + ttl_seconds)
        return value

    async def resolve_socket(self, ctx: SocketContext) -> bool:
        try:
            if ctx.action == "connection":
                token = access_token_from_socket(ctx)
                payload, error = (
                    self.AuthService.decode_token(token) if token else (None, "missing")
                )
                if error or not payload or payload.type != "access" or not payload.role:
                    return False
                if not await self.ClientSessionService.is_active(
                    getattr(payload, "sid", None)
                ):
                    return False
                ctx.claims = payload.model_dump()
                return True

            claims = ctx.claims or {}
            # La sesión server-side es la autoridad del socket: el handshake ya
            # exigió un access token vigente y la revocación lo corta aquí.
            if not await self.ClientSessionService.is_active(claims.get("sid")):
                return False

            role_value = claims.get("role")
            if role_value is None:
                return False
            role = int(role_value)

            async def _perm():
                return await self.PermissionsService.get_permission(
                    ctx.name, ctx.context, ctx.action, ctx.type_str
                )

            permission = await self._cached(
                f"socket:perm:{ctx.context}:{ctx.name}:{ctx.action}:{ctx.type_str}",
                3600,
                _perm,
            )
            if not permission:
                return False

            async def _link():
                return await self.PermissionsService.check_role_has_permission(
                    role, permission.id
                )

            return await self._cached(
                f"socket:access:{role}:{permission.id}", 60, _link
            )
        except Exception as e:  # noqa: BLE001 — fail-closed: deny sin romper el socket
            logger.error(f"[AuthSocketShield] {type(e).__name__}: {e}")
            return False


# Resolver global por defecto para todos los permisos type='socket'.
Shield.set_socket_resolver(AuthSocketShield())
