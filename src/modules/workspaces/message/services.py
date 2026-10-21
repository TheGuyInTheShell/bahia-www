"""Service: mensajería dirigida.

Todos los miembros autorizados, incluido el reader, pueden dirigir mensajes a
otros Actors. Participar en una conversación no concede edición de
documentos ni promoción a Knowledge.

El mensaje se persiste antes de emitir el evento de socket, y el historial
se recupera por cursor aunque la sesión estuviera desconectada.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_workspaces_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...ai.providers.contracts import resolve_language
from ..actor.repository import ActorRepository
from ..authorization.services import AuthorizationService
from ..command.services import CommandLogService
from ..cursor import decode_cursor, encode_cursor
from ..events import EVENT_MESSAGE_CREATED, publish_workspace_event
from ..exceptions import CapabilityDeniedError
from ..operation.repository import OperationRepository
from ..operation.services import OperationService
from ..session.repository import SessionRepository
from ..session.services import SessionService
from .exceptions import MessageTooLargeError, RecipientNotFoundError
from .repository import MessageRepository
from .schemas import MessageCreate, MessagePage, MessageRead


@Repositories(MessageRepository, SessionRepository, ActorRepository, OperationRepository)
@Services(AuthorizationService, SessionService, OperationService, CommandLogService)
class MessageService(Service):
    MessageRepository: MessageRepository
    SessionRepository: SessionRepository
    ActorRepository: ActorRepository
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
        db: AsyncSession = Depends(get_async_workspaces_db),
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

        # La idempotencia se resuelve **antes** de abrir la sesion
        # emisora: si la sesion es implicita, crearla en cada intento
        # haria que un reintento semantico fuera un conflicto falso. La
        # huella recoge la peticion tal y como la hizo la persona.
        operation = None
        if idempotency_key:
            outcome, error = await self.OperationService.replay_or_create(
                actor_user_id=user_id,
                idempotency_key=idempotency_key,
                kind="message",
                request_payload={
                    "workspace_id": workspace_id,
                    "session_id": payload.session_id,
                    "recipient_actor_id": payload.recipient_actor_id,
                    "text": payload.text,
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

        session, error = await self._resolve_sender_session(
            workspace_id, user_id, payload, db=db
        )
        if error:
            return None, error

        recipient, recipient_session_id, error = await self._resolve_recipient(
            workspace_id, payload.recipient_actor_id, db=db
        )
        if error:
            return None, error

        message = await self.MessageRepository.create_message(
            workspace_id=workspace_id,
            session_id=session.id,
            sender_user_id=user_id,
            sender_actor_id=session.actor_profile_id,
            recipient_session_id=recipient_session_id,
            recipient_actor_id=recipient.id,
            body=payload.text,
            language=resolve_language(
                payload.language, payload.text, fallback=language_fallback or "en"
            ),
            correlation_id=None,
            operation_id=None,
            db=db,
        )
        publish_workspace_event(
            EVENT_MESSAGE_CREATED,
            workspace_id,
            {
                "workspace_id": workspace_id,
                "session_id": message.session_id,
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

    @injectable
    @handle_service_errors
    async def list_messages(
        self,
        workspace_id: int,
        user_id: int,
        session_id: int | None = None,
        after: str | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[MessagePage]:
        """Historial por cursor.

        Autoriza al participante: un reader ve el historial de su sesión,
        no el de cualquier sesión del workspace.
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

        position = decode_cursor(after)
        messages = await self.MessageRepository.list_messages(
            workspace_id=workspace_id,
            session_id=session_id,
            participant_user_ids=None,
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
        payload: MessageCreate,
        db: AsyncSession,
    ):
        """Sesión emisora y Actor contextual del remitente."""
        if payload.session_id is not None:
            session, error = await self.SessionService.require_participant_session(
                workspace_id, user_id, payload.session_id, db=db
            )
            if error:
                return None, error
            if payload.actor_profile_id is not None:
                _, error = await self.AuthorizationService.require_actor_ownership(
                    payload.actor_profile_id, user_id, workspace_id, db=db
                )
                if error:
                    return None, error
            return session, None

        own_actor = await self.ActorRepository.get_actor_profile(
            workspace_id, user_id, db=db
        )
        if own_actor is None:
            return None, CapabilityDeniedError(
                "The actor profile must be completed before sending messages."
            )
        session = await self.SessionRepository.create_session(
            workspace_id=workspace_id,
            owner_user_id=user_id,
            actor_profile_id=own_actor.id,
            kind="user",
            db=db,
        )
        return session, None

    async def _resolve_recipient(self, workspace_id: int, actor_profile_id: int, db):
        """Actor destinatario alcanzable desde el workspace.

        Un Actor que no existe en este workspace no se revela: la respuesta
        es la misma que para cualquier otro recurso no visible. Devuelve el
        Actor y la sesión destinataria, si la tiene.
        """
        recipient = await self.ActorRepository.get_actor_profile_by_id(
            actor_profile_id, db=db
        )
        if recipient is None or recipient.workspace_id != workspace_id:
            return None, None, RecipientNotFoundError()

        sessions = await self.SessionRepository.list_sessions(
            workspace_id, user_id=recipient.user_id, db=db
        )
        recipient_session_id = sessions[0].id if sessions else None
        return recipient, recipient_session_id, None
