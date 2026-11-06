"""Service: sesiones de chat.

Cada sesión es independiente: tiene su propio historial y su propio Actor
contextual. El estado interno de un grafo no se comparte entre sesiones, de
modo que dos chats del mismo workspace no se contaminan.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..authorization.services import AuthorizationService
from ..exceptions import CapabilityDeniedError
from .exceptions import ActorRequiredError, SessionNotFoundError
from .repository import SessionRepository
from .schemas import ChatSessionCreate, ChatSessionRead, RecipientSessionRead


@Repositories(SessionRepository)
@Services(AuthorizationService)
class SessionService(Service):
    SessionRepository: SessionRepository
    AuthorizationService: AuthorizationService

    @injectable
    @handle_service_errors
    async def create_session(
        self,
        workspace_id: int,
        user_id: int,
        payload: ChatSessionCreate,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ChatSessionRead]:
        """Crea una sesión para el User autenticado.

        La sesión selecciona un Actor contextual propio del User y lo exige
        de forma explícita: no hay Actor implícito. Un Actor ajeno es
        suplantación y se rechaza.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error

        actor_profile_id = payload.actor_profile_id
        if actor_profile_id is None:
            return None, ActorRequiredError()

        _, error = await self.AuthorizationService.require_actor_ownership(
            actor_profile_id, user_id, workspace_id, db=db
        )
        if error:
            return None, error

        existing = await self.SessionRepository.get_active_session_for_actor(
            workspace_id, user_id, actor_profile_id, db=db
        )
        if existing is not None:
            return existing, None

        session = await self.SessionRepository.create_session(
            workspace_id=workspace_id,
            owner_user_id=user_id,
            actor_profile_id=actor_profile_id,
            kind=payload.kind,
            db=db,
        )
        return session, None

    @injectable
    @handle_service_errors
    async def list_sessions(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[ChatSessionRead]]:
        """Sesiones del User autenticado en el workspace."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        sessions = await self.SessionRepository.list_sessions(
            workspace_id, user_id=user_id, db=db
        )
        return sessions, None

    @injectable
    @handle_service_errors
    async def list_recipient_sessions(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[RecipientSessionRead]]:
        """Sesiones destinatarias visibles para el User autenticado.

        La autorización se resuelve contra la membresía actual del User, no
        contra el Actor: dirigir mensajes no concede permisos adicionales.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        sessions = await self.SessionRepository.list_recipient_sessions(
            workspace_id, db=db
        )
        return sessions, None

    @injectable
    @handle_service_errors
    async def get_session(
        self,
        session_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ChatSessionRead]:
        session = await self.SessionRepository.get_session(session_id, db=db)
        if session is None:
            return None, SessionNotFoundError()
        return session, None

    @injectable
    @handle_service_errors
    async def require_participant_session(
        self,
        workspace_id: int,
        user_id: int,
        session_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ChatSessionRead]:
        """Comprueba que la sesión pertenece al User en el workspace.

        Autoriza por User, no por Actor: una sesión de otro usuario no es
        accesible ni siquiera si su Actor es visible.
        """
        session = await self.SessionRepository.get_session(session_id, db=db)
        if session is None:
            return None, SessionNotFoundError()
        if session.workspace_id != workspace_id:
            return None, SessionNotFoundError()
        if session.owner_user_id != user_id:
            return None, CapabilityDeniedError()
        return session, None
