"""Resolución del usuario autenticado en la capa API.

El servidor deriva el usuario del JWT: el cliente nunca elige su
identidad, y el modelo tampoco puede cambiar el remitente, el destinatario
ni los permisos de una operación.
"""

import uuid

from fastapi import HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.users.services import UsersService

CORRELATION_HEADER = "X-Correlation-Id"


def extract_token(request: Request) -> str | None:
    """Token de acceso de la petición: cabecera ``Bearer`` o cookie."""
    auth_source = request.headers.get("Authorization") or request.cookies.get(
        "access_token"
    )
    if not auth_source:
        return None
    if auth_source.lower().startswith("bearer "):
        return auth_source.split(" ", 1)[1]
    return auth_source


def correlation_id(request: Request) -> str:
    """Identificador de correlación de la petición.

    Si el cliente lo envía, se respeta: es lo que permite seguir una
    operación de extremo a extremo.
    """
    provided = request.headers.get(CORRELATION_HEADER)
    if provided:
        return provided
    return uuid.uuid4().hex


def active_locale(request: Request) -> str:
    """Idioma activo de la persona.

    Es su preferencia de sesión —la que fija el middleware de
    internacionalización— y es el respaldo cuando el texto no permite
    deducir el idioma.
    """
    return getattr(request.state, "locale", "") or ""


async def current_user_id(
    request: Request,
    users_service: UsersService,
    db: AsyncSession,
) -> int:
    """Identificador del User autenticado.

    Lanza 401 cuando no hay sesión válida. El servidor nunca acepta un
    identificador de usuario vindo del cuerpo de la petición.
    """
    token = extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Missing or invalid token")

    user, error = await users_service.get_current_user_api(token=token, db=db)
    if error or user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return int(user.id)
