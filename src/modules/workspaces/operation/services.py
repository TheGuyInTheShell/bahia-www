"""Service: operaciones e idempotencia.

Cada mutación que exige ``Idempotency-Key`` abre una operación. Repetir la
misma clave con el mismo cuerpo devuelve el resultado guardado en lugar de
repetir el efecto; repetirla con otro cuerpo es un conflicto.

La operación es también el registro auditable de la mutación: guarda su
estado final, su resultado y su código de fallo, nunca el razonamiento del
modelo.
"""

import hashlib
import json
from typing import Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..actor.repository import ActorRepository
from ..authorization.services import AuthorizationService
from ..exceptions import CapabilityDeniedError
from ..message.repository import MessageRepository
from ..session.repository import SessionRepository
from .constants import (
    OPERATION_FAILED,
    OPERATION_PROCESSING,
    OPERATION_REJECTED,
    OPERATION_SUCCEEDED,
    OPERATION_TIMED_OUT,
)
from .exceptions import IdempotencyKeyReusedError, OperationNotFoundError
from .repository import OperationRepository
from .schemas import OperationDetail, OperationRead


def request_fingerprint(payload: Any) -> str:
    """Huella estable del cuerpo de una petición.

    La misma clave con otra carga produce otra huella, y eso es un
    conflicto: la clave identifica una intención, no un sobre.
    """
    canonical = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class OperationOutcome:
    """Resultado de ``replay_or_create``.

    ``replay`` distingue un reintento de una operación nueva: si viene
    informado, la operación ya existía y su resultado es el guardado.
    """

    def __init__(self, operation: OperationRead, replay: bool, message_id: int | None = None):
        self.operation = operation
        self.replay = replay
        self.message_id = message_id

    @property
    def is_replay(self) -> bool:
        return self.replay


#: Prefijo de la referencia que apunta a un mensaje.
MESSAGE_REF_PREFIX = "message:"


@Repositories(
    OperationRepository,
    MessageRepository,
    ActorRepository,
    SessionRepository,
)
@Services(AuthorizationService)
class OperationService(Service):
    OperationRepository: OperationRepository
    MessageRepository: MessageRepository
    ActorRepository: ActorRepository
    SessionRepository: SessionRepository
    AuthorizationService: AuthorizationService

    async def _message_for_operation(self, operation: OperationRead, db: AsyncSession):
        message_id = self.message_id_from_ref(operation.result_ref)
        if message_id is None:
            return None
        return await self.MessageRepository.get_message(message_id, db=db)

    async def _actor_title(self, actor_id: int | None, db: AsyncSession) -> str | None:
        if actor_id is None:
            return None
        return await self.ActorRepository.get_actor_profile_title(actor_id, db=db)

    async def _enrich_operation(
        self, operation: OperationRead, db: AsyncSession
    ) -> OperationRead:
        message = await self._message_for_operation(operation, db=db)
        if message is None:
            title = await self._actor_title(operation.actor_profile_id, db=db)
            return operation.model_copy(update={"actor_title": title})
        return operation.model_copy(
            update={
                "actor_title": await self._actor_title(message.sender_actor_id, db=db),
                "recipient_actor_title": await self._actor_title(
                    message.recipient_actor_id, db=db
                ),
            }
        )

    @injectable
    @handle_service_errors
    async def replay_or_create(
        self,
        actor_user_id: int,
        idempotency_key: str,
        kind: str,
        request_payload: Any,
        workspace_id: int | None = None,
        actor_profile_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OperationOutcome]:
        """Devuelve la operación existente o abre una nueva.

        Una clave repetida con la misma carga devuelve la operación previa.
        Una clave repetida con otra carga es un conflicto.
        """
        fingerprint = request_fingerprint(request_payload)
        existing = await self.OperationRepository.get_operation_by_idempotency(
            actor_user_id, idempotency_key, db=db
        )
        if existing is not None:
            if existing.request_hash != fingerprint:
                return None, IdempotencyKeyReusedError()
            return OperationOutcome(existing, replay=True), None

        operation = await self.OperationRepository.create_operation(
            actor_user_id=actor_user_id,
            idempotency_key=idempotency_key,
            kind=kind,
            request_hash=fingerprint,
            workspace_id=workspace_id,
            actor_profile_id=actor_profile_id,
            db=db,
        )
        if operation is None:
            existing = await self.OperationRepository.get_operation_by_idempotency(
                actor_user_id, idempotency_key, db=db
            )
            if existing is not None:
                if existing.request_hash != fingerprint:
                    return None, IdempotencyKeyReusedError()
                return OperationOutcome(existing, replay=True), None
            return None, OperationNotFoundError()
        return OperationOutcome(operation, replay=False), None

    @staticmethod
    def message_id_from_ref(result_ref: str | None) -> int | None:
        """Identificador del mensaje al que apunta una referencia.

        La referencia de resultado de una operación de mensaje tiene la
        forma ``message:<id>``. Cualquier otra forma no apunta a un
        mensaje.
        """
        if not result_ref or not result_ref.startswith(MESSAGE_REF_PREFIX):
            return None
        suffix = result_ref[len(MESSAGE_REF_PREFIX) :]
        return int(suffix) if suffix.isdigit() else None

    @injectable
    @handle_service_errors
    async def mark_processing(        self,
        operation_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OperationRead]:
        updated = await self.OperationRepository.update_operation(
            operation_id, {"status": OPERATION_PROCESSING}, db=db
        )
        if updated is None:
            return None, OperationNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def complete(
        self,
        operation_id: int,
        result_ref: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OperationRead]:
        """Cierra la operación con éxito."""
        updated = await self.OperationRepository.update_operation(
            operation_id,
            {"status": OPERATION_SUCCEEDED, "result_ref": result_ref},
            db=db,
        )
        if updated is None:
            return None, OperationNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def fail(
        self,
        operation_id: int,
        failure_code: str,
        status: str = OPERATION_FAILED,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OperationRead]:
        """Cierra la operación con un código de fallo estable."""
        if status not in (
            OPERATION_FAILED,
            OPERATION_REJECTED,
            OPERATION_TIMED_OUT,
        ):
            status = OPERATION_FAILED
        updated = await self.OperationRepository.update_operation(
            operation_id, {"status": status, "failure_code": failure_code}, db=db
        )
        if updated is None:
            return None, OperationNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def get_operation(
        self,
        operation_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OperationRead]:
        operation = await self.OperationRepository.get_operation(operation_id, db=db)
        if operation is None:
            return None, OperationNotFoundError()
        if operation.workspace_id is not None:
            _, error = await self.AuthorizationService.resolve_capabilities(
                operation.workspace_id, user_id, db=db
            )
            if error:
                return None, error
        enriched = await self._enrich_operation(operation, db=db)
        message = await self._message_for_operation(operation, db=db)
        can_view_content = False
        content: str | None = None
        if message is not None:
            if message.sender_user_id == user_id:
                can_view_content = True
            elif message.recipient_session_id is not None:
                recipient_session = await self.SessionRepository.get_session(
                    message.recipient_session_id, db=db
                )
                can_view_content = (
                    recipient_session is not None
                    and recipient_session.owner_user_id == user_id
                )
            if can_view_content:
                content = message.body
        return (
            OperationDetail(
                **enriched.model_dump(),
                content=content,
                can_view_content=can_view_content,
            ),
            None,
        )

    @injectable
    @handle_service_errors
    async def reject(
        self,
        operation_id: int,
        user_id: int,
        reason: str = "",
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OperationRead]:
        """Descarta una propuesta pendiente de aclaración.

        La operación queda registrada como rechazada con su motivo. No
        muta ningún documento: una propuesta rechazada no escribe nada.
        """
        operation = await self.OperationRepository.get_operation(operation_id, db=db)
        if operation is None:
            return None, OperationNotFoundError()
        if operation.actor_user_id != user_id:
            return None, CapabilityDeniedError()
        if operation.workspace_id is not None:
            _, error = await self.AuthorizationService.resolve_capabilities(
                operation.workspace_id, user_id, db=db
            )
            if error:
                return None, error

        updated = await self.OperationRepository.update_operation(
            operation_id,
            {
                "status": OPERATION_REJECTED,
                "failure_code": reason or "rejected_by_owner",
            },
            db=db,
        )
        if updated is None:
            return None, OperationNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def list_operations(
        self,
        workspace_id: int,
        user_id: int,
        status: str | None = None,
        after_id: int | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[OperationRead]]:
        """Operaciones del workspace. Solo para miembros autorizados."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        operations = await self.OperationRepository.list_operations(
            workspace_id, status=status, after_id=after_id, limit=limit, db=db
        )
        enriched = [await self._enrich_operation(operation, db=db) for operation in operations]
        return enriched, None
