"""Helpers del árbol API de automations (spec 020, contracts/api.md)."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.lib.decorators.exceptions import BaseError
from src.addons.automations.runtime.dispatcher import get_dispatcher
from src.modules.users.services import UsersService


async def current_user_id(
    request: Request,
    users_service: UsersService,
    db: AsyncSession,
) -> int:
    """Resuelve el id del usuario autenticado; 401 si no hay sesión válida."""
    user, _ = await users_service.get_current_user_api(
        token=request.cookies.get("access_token", ""), db=db
    )
    if not user or not isinstance(user.id, int):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user.id


def http_status_for(error: BaseError) -> int:
    """Mapea un error de dominio a su status HTTP estable."""
    return int(getattr(error, "status_code", 400) or 400)


def raise_http(error: BaseError) -> None:
    """Convierte un `ServiceResult` error en `HTTPException` con código estable."""
    raise HTTPException(
        status_code=http_status_for(error),
        detail={"code": getattr(error, "code", "automation_error"), "message": str(error)},
    )


def publish_execution(execution_uid: UUID) -> None:
    """Enqueues an execution **after** the commit.

    Enqueueing first would run a job the transaction may then roll back. The
    `queued` row is already committed, so if the publish fails recovery reclaims
    it: losing the publish delays the run, it does not lose it.
    """
    get_dispatcher().publish(execution_uid)


__all__ = [
    "current_user_id",
    "http_status_for",
    "publish_execution",
    "raise_http",
]
