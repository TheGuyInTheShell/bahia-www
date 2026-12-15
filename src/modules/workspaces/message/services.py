"""Service: mensajería privada entre sesiones.

Todos los miembros autorizados, incluido el reader, pueden dirigir mensajes a
otra sesión del Workspace. Participar en una conversación no concede edición
de documentos ni promoción a Knowledge.

El mensaje se persiste antes de emitir el evento de socket, y el historial
se recupera por cursor aunque la sesión estuviera desconectada. El cuerpo de
una conversación solo se entrega a sus dos sesiones participantes.
"""

import uuid

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...ai.providers.contracts import resolve_language
from ..authorization.services import AuthorizationService
from ..command.services import CommandLogService
from ..cursor import decode_cursor, encode_cursor
from ..events import EVENT_MESSAGE_CREATED, publish_workspace_event
from ..exceptions import CapabilityDeniedError
from ..membership.constants import MEMBERSHIP_ACTIVE
from ..membership.repository import MembershipRepository
from ..operation.repository import OperationRepository
from ..operation.services import OperationService
from ..session.constants import SESSION_ACTIVE
from ..session.exceptions import ActorRequiredError, SessionNotActiveError
from ..session.repository import SessionRepository
from ..session.services import SessionService
from .constants import MESSAGE_REQUEST, MESSAGE_RESPONSE
from .exceptions import MessageTooLargeError, RecipientNotFoundError
from .repository import MessageRepository
from .schemas import MessageCreate, MessagePage, MessageRead


@Repositories(
    MessageRepository, SessionRepository, MembershipRepository, OperationRepository
)
@Services(AuthorizationService, SessionService, OperationService, CommandLogService)
class MessageService(Service):
    MessageRepository: MessageRepository
    SessionRepository: SessionRepository
    MembershipRepository: MembershipRepository
    OperationRepository: OperationRepository
    AuthorizationService: AuthorizationService
    SessionService: SessionService
    OperationService: OperationService
    CommandLogService: CommandLogService

    @injectable
    @handle_service_errors
    async def send_message(
        self,
        workspace_id: int,
        user_id: int,
        payload: MessageCreate,
        idempotency_key: str | None = None,
        max_chars: int | None = None,
        language_fallback: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[MessageRead]:
        """Persiste un mensaje dirigido.

        El límite de tamaño se aplica al cuerpo completo: si se excede, el
        mensaje se rechaza. Nunca se trunca ni se divide.
        """
        limit = max_chars if max_chars is not None else settings.MESSAGE_MAX_CHARS
        if len(payload.text) > limit:
            return None, MessageTooLargeError(
                f"The message is {len(payload.text)} characters; the limit is {limit}."
            )

        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error

        # La idempotencia se resuelve antes de validar las sesiones: la
        # huella recoge la intención explícita (sesión emisora, sesión
        # destinataria y texto). Un reintento devuelve el mensaje original
        # sin repetir el efecto.
        operation = None
        if idempotency_key:
            outcome, error = await self.OperationService.replay_or_create(
                actor_user_id=user_id,
                idempotency_key=idempotency_key,
                kind="message",
                request_payload={
                    "workspace_id": workspace_id,
                    "session_id": payload.session_id,
                    "recipient_session_id": payload.recipient_session_id,
                    "text": payload.text,
                    "correlation_id": payload.correlation_id,
                },
                workspace_id=workspace_id,
                db=db,
            )
            if error:
                return None, error

            if outcome.is_replay:
                message_id = OperationService.message_id_from_ref(
                    outcome.operation.result_ref
                )
                if message_id is not None:
                    stored = await self.MessageRepository.get_message(
                        message_id, db=db
                    )
                    if stored is not None:
                        return stored, None
            operation = outcome.operation

        sender_session, error = await self._resolve_sender_session(
            workspace_id, user_id, payload.session_id, db=db
        )
        if error:
            return None, error

        recipient_session, error = await self._resolve_recipient_session(
            workspace_id, payload.recipient_session_id, db=db
        )
        if error:
            return None, error

        # Sin correlación nace una solicitud y el backend abre la clave. Con
        # correlación solo se acepta una respuesta que invierta exactamente
        # la dirección de la solicitud original del mismo Workspace.
        kind = MESSAGE_REQUEST
        correlation_id = payload.correlation_id or str(uuid.uuid4())
        if payload.correlation_id is not None:
            original = await self.MessageRepository.get_request_by_correlation(
                workspace_id, payload.correlation_id, db=db
            )
            if original is None or not self._is_valid_response(
                original, sender_session.id, recipient_session.id
            ):
                return None, RecipientNotFoundError()
            kind = MESSAGE_RESPONSE

        message = await self.MessageRepository.create_message(
            workspace_id=workspace_id,
            session_id=sender_session.id,
            sender_user_id=user_id,
            sender_actor_id=sender_session.actor_profile_id,
            recipient_session_id=recipient_session.id,
            recipient_actor_id=recipient_session.actor_profile_id,
            body=payload.text,
            kind=kind,
            language=resolve_language(
                payload.language, payload.text, fallback=language_fallback or "en"
            ),
            correlation_id=correlation_id,
            operation_id=operation.id if operation is not None else None,
            db=db,
        )
        publish_workspace_event(
            EVENT_MESSAGE_CREATED,
            workspace_id,
            {
                "workspace_id": workspace_id,
                "session_id": message.session_id,
                "recipient_session_id": message.recipient_session_id,
                "message": message.model_dump(mode="json"),
            },
        )

        await self.CommandLogService.record_ingress(
            user_id=user_id,
            instruction=payload.text,
            workspace_id=workspace_id,
            session_id=message.session_id,
            actor_profile_id=message.sender_actor_id,
            language=message.language,
            db=db,
        )

        if operation is not None:
            await self.OperationService.complete(
                operation.id, result_ref=f"message:{message.id}", db=db
            )

        return message, None

    @staticmethod
    def _is_valid_response(
        original: MessageRead,
        sender_session_id: int,
        recipient_session_id: int,
    ) -> bool:
        """La respuesta debe invertir la dirección de la solicitud original."""
        return (
            original.recipient_session_id == sender_session_id
            and original.session_id == recipient_session_id
            and sender_session_id != recipient_session_id
        )

    @injectable
    @handle_service_errors
    async def list_messages(
        self,
        workspace_id: int,
        user_id: int,
        session_id: int | None = None,
        after: str | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[MessagePage]:
        """Historial por cursor.

        Autoriza al participante: sin sesión explícita solo se ven los
        mensajes de las sesiones del User; con sesión explícita, esa sesión
        debe ser suya. Nunca se expone el historial completo del Workspace.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error

        if session_id is not None:
            _, error = await self.SessionService.require_participant_session(
                workspace_id, user_id, session_id, db=db
            )
            if error:
                return None, error
            participant_session_ids = [session_id]
        else:
            # Sin sesión explícita, el historial se limita a las sesiones
            # del User: incluye lo que envió y lo que recibió, nunca el
            # cuerpo de conversaciones ajenas.
            sessions = await self.SessionRepository.list_sessions(
                workspace_id, user_id=user_id, db=db
            )
            participant_session_ids = [session.id for session in sessions]

        position = decode_cursor(after)
        messages = await self.MessageRepository.list_messages(
            workspace_id=workspace_id,
            participant_session_ids=participant_session_ids,
            after=position,
            limit=limit,
            db=db,
        )
        next_cursor = None
        if messages and len(messages) == limit:
            last = messages[-1]
            next_cursor = encode_cursor(last.created_at, last.id)
        return MessagePage(items=messages, next_cursor=next_cursor), None

    async def _resolve_sender_session(
        self,
        workspace_id: int,
        user_id: int,
        session_id: int,
        db: AsyncSession,
    ):
        """Sesión emisora explícita, propiedad del User y con Actor vigente."""
        session, error = await self.SessionService.require_participant_session(
            workspace_id, user_id, session_id, db=db
        )
        if error:
            return None, error

        membership = await self.MembershipRepository.get_membership(
            workspace_id, user_id, db=db
        )
        if isinstance(membership, tuple):
            membership = membership[0]
        if membership is None or getattr(membership, "status", None) != MEMBERSHIP_ACTIVE:
            return None, CapabilityDeniedError()
        if session.status != SESSION_ACTIVE:
            return None, SessionNotActiveError()
        if session.actor_profile_id is None:
            return None, ActorRequiredError()

        _, error = await self.AuthorizationService.require_actor_ownership(
            session.actor_profile_id, user_id, workspace_id, db=db
        )
        if error:
            return None, error
        return session, None

    async def _resolve_recipient_session(
        self,
        workspace_id: int,
        session_id: int,
        db: AsyncSession,
    ):
        """Sesión destinataria vigente dentro del workspace.

        Se revalida de forma independiente del catálogo: la sesión sigue
        activa, su Actor existe y sigue perteneciendo a su dueño, y el dueño
        conserva una membresía activa. Cualquier fallo se presenta como
        destinatario no alcanzable para no revelar estado ajeno.
        """
        session = await self.SessionRepository.get_session(session_id, db=db)
        if session is None or session.workspace_id != workspace_id:
            return None, RecipientNotFoundError()
        if session.status != SESSION_ACTIVE:
            return None, SessionNotActiveError()
        if session.actor_profile_id is None:
            return None, ActorRequiredError()

        membership = await self.MembershipRepository.get_membership(
            workspace_id, session.owner_user_id, db=db
        )
        if isinstance(membership, tuple):
            membership = membership[0]
        if membership is None or getattr(membership, "status", None) != MEMBERSHIP_ACTIVE:
            return None, RecipientNotFoundError()

        _, error = await self.AuthorizationService.require_actor_ownership(
            session.actor_profile_id,
            session.owner_user_id,
            workspace_id,
            db=db,
        )
        if error:
            return None, RecipientNotFoundError()
        return session, None
