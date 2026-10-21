"""Service: auditoría.

Registra decisiones y mutaciones con usuario, Actor, sesión, workspace,
operación, origen, revisión y resultado.

Dos reglas del spec se aplican aquí: la auditoría **nunca** guarda
razonamiento oculto del modelo, y los metadatos se redactan antes de
persistirse para que ningún secreto llegue a la base.
"""

from typing import Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..authorization.services import AuthorizationService
from .repository import AuditRepository
from .schemas import AuditEventRead

# Claves de metadato cuyo valor nunca se persiste.
REDACTED_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "auth",
        "authorization",
        "cookie",
        "password",
        "secret",
        "token",
        "prompt",
        "system_prompt",
        "chain_of_thought",
        "cot",
    }
)

# Valores de texto que se sustituyen por un marcador.
REDACTED_PLACEHOLDER = "[redacted]"


def redact_metadata(metadata: dict | None) -> dict:
    """Sustituye secretos y razonamiento por un marcador.

    La redacción es por clave y no por formato: una clave sensible nunca
    guarda su valor, aunque el valor no tenga forma de secreto.
    """
    if not metadata:
        return {}
    clean: dict[str, Any] = {}
    for key, value in metadata.items():
        if key.lower() in REDACTED_KEYS:
            clean[key] = REDACTED_PLACEHOLDER
        elif isinstance(value, dict):
            clean[key] = redact_metadata(value)
        else:
            clean[key] = value
    return clean


@Repositories(AuditRepository)
@Services(AuthorizationService)
class AuditService(Service):
    AuditRepository: AuditRepository
    AuthorizationService: AuthorizationService

    @injectable
    @handle_service_errors
    async def record(
        self,
        user_id: int,
        event_type: str,
        resource_ref: str = "",
        decision: str = "",
        reason_codes: list[str] | None = None,
        metadata: dict | None = None,
        operation_id: int | None = None,
        workspace_id: int | None = None,
        session_id: int | None = None,
        actor_profile_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[AuditEventRead]:
        """Añade una entrada de auditoría ya redactada."""
        event = await self.AuditRepository.append(
            user_id=user_id,
            event_type=event_type,
            resource_ref=resource_ref,
            decision=decision,
            reason_codes=reason_codes,
            metadata=redact_metadata(metadata),
            operation_id=operation_id,
            workspace_id=workspace_id,
            session_id=session_id,
            actor_profile_id=actor_profile_id,
            db=db,
        )
        return event, None

    @injectable
    @handle_service_errors
    async def list_events(
        self,
        workspace_id: int,
        user_id: int,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[list[AuditEventRead]]:
        """Entradas de auditoría del workspace. Solo para miembros autorizados."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        events = await self.AuditRepository.list_events(workspace_id, limit=limit, db=db)
        return events, None
