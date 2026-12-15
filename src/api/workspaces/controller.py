"""Controller API: Workspaces.

Superficie HTTP del workspace y de lo que ocurre dentro de él: ciclo de
vida, membresías, contexto de Actor, invitaciones, sesiones, mensajería
dirigida, documentos y operaciones.

Todas las rutas exigen sesión. El servidor deriva el usuario del JWT y
resuelve las capacidades contra esa identidad: el cliente nunca elige su
remitente, su destinatario ni sus permisos.
"""

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_db
from core.lib.decorators import Delete, Get, Patch, Post, Put
from core.lib.decorators.services import Services
from core.lib.http.errors import api_error, correlation_id
from core.lib.i18n.dependencies import active_locale
from core.lib.register import Controller
from core.security.guards import guard
from core.security.shield import Shield

from src.api.workspaces.types import OperationReject
from src.api.operations.types import (
    QueryOperationRequest,
    QueryOperationResponse,
    QueryOperationTarget,
)
from src.modules.ai.operations.services import QueryOperationService
from src.modules.users.services import UsersService
from src.modules.workspaces.actor.schemas import ActorProfileUpdate, ActorProfileWrite
from src.modules.workspaces.actor.services import ActorService
from src.modules.workspaces.authorization.services import AuthorizationService
from src.modules.documents.commit_index.reindex import CommitIndexReindexService
from src.modules.workspaces.document.services import DocumentRefService
from src.modules.workspaces.invitation.schemas import InvitationCreate
from src.modules.workspaces.invitation.services import InvitationService
from src.modules.workspaces.membership.schemas import MembershipCapabilitiesUpdate
from src.modules.workspaces.membership.services import MembershipService
from src.modules.workspaces.message.schemas import MessageCreate
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.operation.services import OperationService
from src.modules.workspaces.search.schemas import SearchRequest, SearchHitRead, WorkspaceSearchResponse
from src.modules.workspaces.search.services import SearchService
from src.modules.workspaces.session.schemas import ChatSessionCreate
from src.modules.workspaces.session.services import SessionService
from src.modules.workspaces.workspace.schemas import WorkspaceCreate, WorkspaceUpdate
from src.modules.workspaces.workspace.services import WorkspaceService


@Shield.register(context="Workspaces API")
@Services(
    UsersService,
    WorkspaceService,
    MembershipService,
    ActorService,
    InvitationService,
    SessionService,
    MessageService,
    OperationService,
    DocumentRefService,
    SearchService,
    AuthorizationService,
    CommitIndexReindexService,
    QueryOperationService,
)
class WorkspacesController(Controller):
    UsersService: UsersService
    WorkspaceService: WorkspaceService
    MembershipService: MembershipService
    ActorService: ActorService
    InvitationService: InvitationService
    SessionService: SessionService
    MessageService: MessageService
    OperationService: OperationService
    DocumentRefService: DocumentRefService
    SearchService: SearchService
    AuthorizationService: AuthorizationService
    CommitIndexReindexService: CommitIndexReindexService
    QueryOperationService: QueryOperationService

    # --- Ciclo de vida del workspace ---------------------------------------

    @Get("/")
    @Shield.need(
        name="workspaces.read",
        action="read",
        type="endpoint",
        description="Lista los workspaces visibles para el usuario autenticado.",
    )
    async def list_workspaces(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.WorkspaceService.list_workspaces(user_id)
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/")
    @Shield.need(
        name="workspaces.create",
        action="create",
        type="endpoint",
        description="Crea un workspace; quien lo crea queda como owner.",
    )
    async def create_workspace(
        self,
        request: Request,
        payload: WorkspaceCreate,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.WorkspaceService.create_workspace(
            owner_user_id=user_id,
            title=payload.title,
            description=payload.description,
            goals=payload.goals,
            visibility=payload.visibility,
            access_mode=payload.access_mode,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}")
    @Shield.need(
        name="workspaces.read",
        action="read",
        type="endpoint",
        description="Detalle de un workspace visible para el solicitante.",
    )
    async def get_workspace(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.WorkspaceService.get_workspace(workspace_id)
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Patch("/{workspace_id}")
    @Shield.need(
        name="workspaces.update",
        action="update",
        type="endpoint",
        description="Actualiza los datos de un workspace. Solo el owner.",
    )
    async def update_workspace(
        self,
        request: Request,
        workspace_id: int,
        payload: WorkspaceUpdate,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.WorkspaceService.update_workspace(
            workspace_id, user_id, payload
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/archive")
    @Shield.need(
        name="workspaces.archive",
        action="update",
        type="endpoint",
        description="Archiva un workspace: queda en solo lectura sin borrar datos.",
    )
    async def archive_workspace(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.WorkspaceService.archive_workspace(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/restore")
    @Shield.need(
        name="workspaces.archive",
        action="update",
        type="endpoint",
        description="Restaura un workspace archivado.",
    )
    async def restore_workspace(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.WorkspaceService.restore_workspace(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    # --- Membresías --------------------------------------------------------

    @Post("/{workspace_id}/join")
    @Shield.need(
        name="workspaces.join",
        action="create",
        type="endpoint",
        description="Entra a un workspace público.",
    )
    async def join_workspace(
        self,
        request: Request,
        workspace_id: int,
        payload: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.MembershipService.join_workspace(
            workspace_id, user_id, payload
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/members")
    @Shield.need(
        name="workspaces.members.read",
        action="read",
        type="endpoint",
        description="Lista las membresías de un workspace.",
    )
    async def list_members(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.MembershipService.list_members(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Put("/{workspace_id}/members/{membership_id}/capabilities")
    @Shield.need(
        name="workspaces.members.update",
        action="update",
        type="endpoint",
        description="Ajusta las capacidades de un miembro. Solo el owner.",
    )
    async def update_member_capabilities(
        self,
        request: Request,
        workspace_id: int,
        membership_id: int,
        payload: MembershipCapabilitiesUpdate,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.MembershipService.update_member_capabilities(
            workspace_id, user_id, membership_id, payload.capabilities
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/membership")
    @Shield.need(
        name="workspaces.membership.read",
        action="read",
        type="endpoint",
        description="Capacidades actuales y estado del onboarding del Actor.",
    )
    async def get_membership_state(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.MembershipService.get_membership_state(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    # --- Contexto de Actor --------------------------------------------------

    @Put("/{workspace_id}/actor-profile")
    @Shield.need(
        name="workspaces.actor.write",
        action="update",
        type="endpoint",
        description="Crea o actualiza el perfil contextual del Actor del usuario.",
    )
    async def upsert_actor_profile(
        self,
        request: Request,
        workspace_id: int,
        payload: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.upsert_actor_profile(
            workspace_id, user_id, payload
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/actor-profile")
    @Shield.need(
        name="workspaces.actor.read",
        action="read",
        type="endpoint",
        description="Perfil contextual del Actor del usuario en el workspace.",
    )
    async def get_actor_profile(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.get_actor_profile(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/actors")
    @Shield.need(
        name="workspaces.actors.read",
        action="read",
        type="endpoint",
        description="Lista los Actors visibles para dirigir mensajes.",
    )
    async def list_actors(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.list_actors(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/actors")
    @Shield.need(
        name="workspaces.actors.create",
        action="create",
        type="endpoint",
        description="Crea un Actor nuevo para el usuario autenticado en el workspace.",
    )
    async def create_actor(
        self,
        request: Request,
        workspace_id: int,
        payload: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.create_actor_profile(
            workspace_id, user_id, payload
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/actors/mine")
    @Shield.need(
        name="workspaces.actors.list",
        action="read",
        type="endpoint",
        description="Lista los perfiles completos de Actor del usuario autenticado en el workspace.",
    )
    async def list_my_actors(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.list_own_actors(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Patch("/{workspace_id}/actors/{actor_id}")
    @Shield.need(
        name="workspaces.actors.update",
        action="update",
        type="endpoint",
        description="Actualiza un Actor del usuario autenticado en el workspace cuando es dueño.",
    )
    async def update_actor(
        self,
        request: Request,
        workspace_id: int,
        actor_id: int,
        payload: ActorProfileUpdate,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.update_actor_profile(
            actor_id, user_id, workspace_id, payload
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Delete("/{workspace_id}/actors/{actor_id}")
    @Shield.need(
        name="workspaces.actors.delete",
        action="delete",
        type="endpoint",
        description="Borra un Actor del usuario autenticado en el workspace cuando es dueño.",
    )
    async def delete_actor(
        self,
        request: Request,
        workspace_id: int,
        actor_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.ActorService.delete_actor_profile(
            actor_id, user_id, workspace_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return {"deleted": bool(result)}

    # --- Invitaciones -------------------------------------------------------

    @Post("/{workspace_id}/invitations")
    @Shield.need(
        name="workspaces.invitations.create",
        action="create",
        type="endpoint",
        description="Crea una invitación privada de un solo canje. Solo el owner.",
    )
    async def create_invitation(
        self,
        request: Request,
        workspace_id: int,
        payload: InvitationCreate,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.InvitationService.create_invitation(
            workspace_id, user_id, payload.expires_at
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/invitations")
    @Shield.need(
        name="workspaces.invitations.read",
        action="read",
        type="endpoint",
        description="Lista las invitaciones de un workspace. Solo el owner.",
    )
    async def list_invitations(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.InvitationService.list_invitations(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Delete("/{workspace_id}/invitations/{invitation_id}")
    @Shield.need(
        name="workspaces.invitations.revoke",
        action="update",
        type="endpoint",
        description="Revoca una invitación no canjeada. Solo el owner.",
    )
    async def revoke_invitation(
        self,
        request: Request,
        workspace_id: int,
        invitation_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.InvitationService.revoke_invitation(
            workspace_id, user_id, invitation_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    # --- Sesiones -----------------------------------------------------------

    @Get("/{workspace_id}/sessions")
    @Shield.need(
        name="workspaces.sessions.read",
        action="read",
        type="endpoint",
        description="Lista las sesiones del usuario en el workspace.",
    )
    async def list_sessions(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.SessionService.list_sessions(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/recipient-sessions")
    @Shield.need(
        name="workspaces.sessions.read",
        action="read",
        type="endpoint",
        description="Lista las sesiones destinatarias visibles para dirigir mensajes.",
    )
    async def list_recipient_sessions(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.SessionService.list_recipient_sessions(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/sessions")
    @Shield.need(
        name="workspaces.sessions.create",
        action="create",
        type="endpoint",
        description="Crea una sesión de chat independiente.",
    )
    async def create_session(
        self,
        request: Request,
        workspace_id: int,
        payload: ChatSessionCreate,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.SessionService.create_session(
            workspace_id, user_id, payload
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    # --- Mensajería ---------------------------------------------------------

    @Post("/{workspace_id}/messages")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_MESSAGES_REQUESTS,
        window=settings.RATE_LIMIT_MESSAGES_WINDOW,
    )
    @Shield.need(
        name="workspaces.messages.create",
        action="create",
        type="endpoint",
        description="Envía un mensaje dirigido a otro Actor del workspace.",
    )
    async def send_message(
        self,
        request: Request,
        workspace_id: int,
        payload: MessageCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.MessageService.send_message(
            workspace_id=workspace_id,
            user_id=user_id,
            payload=payload,
            idempotency_key=idempotency_key,
            language_fallback=active_locale(request),
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/messages")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_MESSAGES_REQUESTS,
        window=settings.RATE_LIMIT_MESSAGES_WINDOW,
    )
    @Shield.need(
        name="workspaces.messages.read",
        action="read",
        type="endpoint",
        description="Historial de mensajes por cursor.",
    )
    async def list_messages(
        self,
        request: Request,
        workspace_id: int,
        session_id: int | None = None,
        after: str | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.MessageService.list_messages(
            workspace_id=workspace_id,
            user_id=user_id,
            session_id=session_id,
            after=after,
            limit=limit,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    # --- Documentos y búsqueda --------------------------------------------

    @Get("/{workspace_id}/documents")
    @Shield.need(
        name="workspaces.documents.read",
        action="read",
        type="endpoint",
        description="Lista las referencias documentales del workspace.",
    )
    async def list_documents(
        self,
        request: Request,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.DocumentRefService.list_documents(
            workspace_id, user_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/documents/{document_id}")
    @Shield.need(
        name="workspaces.documents.read",
        action="read",
        type="endpoint",
        description="Referencia de un documento con su procedencia.",
    )
    async def get_document(
        self,
        request: Request,
        workspace_id: int,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.DocumentRefService.get_document(
            workspace_id, user_id, document_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/documents/{document_id}/reindex")
    @Shield.need(
        name="workspaces.documents.write",
        action="update",
        type="endpoint",
        description="Reindexa un documento cuyo índice quedó desactualizado.",
    )
    async def reindex_document(
        self,
        request: Request,
        workspace_id: int,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.DocumentRefService.reindex_document(
            workspace_id, user_id, document_id
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/commits/{commit_sha}/reindex")
    @Shield.need(
        name="workspaces.documents.write",
        action="update",
        type="endpoint",
        description="Reindexa memo y diff de un commit del Workspace.",
    )
    async def reindex_commit(
        self,
        request: Request,
        workspace_id: int,
        commit_sha: str,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        workspace, error = await self.WorkspaceService.get_workspace(workspace_id)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.CommitIndexReindexService.reindex_commit(
            scope="workspace",
            repo_ref=workspace.repo_ref,
            workspace_id=workspace_id,
            commit_sha=commit_sha,
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/{workspace_id}/search")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="workspaces.search",
        action="read",
        type="endpoint",
        description="Busca en el alcance autorizado y devuelve fragmentos con su fuente.",
    )
    async def search(
        self,
        request: Request,
        workspace_id: int,
        payload: SearchRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.SearchService.search(
            workspace_id=workspace_id,
            user_id=user_id,
            query=payload.query,
            area=payload.area,
            limit=payload.limit,
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return WorkspaceSearchResponse(
            retrieval=result.retrieval,
            hits=[
                SearchHitRead(
                    reference=hit.reference,
                    path=hit.path,
                    commit=hit.commit,
                    excerpt=hit.excerpt,
                    score=hit.score,
                    document_id=hit.document_id,
                    scope=hit.scope,
                    source_kind=hit.source_kind,
                    workspace_id=hit.workspace_id,
                    repo_ref=hit.repo_ref,
                    commit_sha=hit.commit_sha,
                    index_status=hit.index_status,
                )
                for hit in result.hits
            ],
        )

    @Post("/{workspace_id}/query-operations")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="workspaces.query.execute",
        action="read",
        type="endpoint",
        description="Consulta explícita sobre destinos autorizados del Workspace.",
    )
    async def query_operation(
        self,
        request: Request,
        workspace_id: int,
        payload: QueryOperationRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.QueryOperationService.execute(
            user_id=user_id,
            instruction=payload.instruction,
            workspace_id=workspace_id,
            operation_id=payload.operation_id,
            locale=active_locale(request),
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        assert result is not None
        return QueryOperationResponse(
            status=result.status,
            answer=result.answer,
            citations=list(result.citations),
            destinations=[
                QueryOperationTarget(
                    id=destination.id,
                    scope=destination.scope,
                    repo_ref=destination.repo_ref,
                    workspace_id=destination.workspace_id,
                    category=destination.category,
                    area=destination.area,
                )
                for destination in result.destinations
            ],
            hits=list(result.hits),
            clarification=result.clarification,
        )

    # --- Operaciones --------------------------------------------------------

    @Post("/{workspace_id}/operations/{operation_id}/reject")
    @Shield.need(
        name="workspaces.operations.update",
        action="update",
        type="endpoint",
        description="Descarta una propuesta pendiente de aclaración.",
    )
    async def reject_operation(
        self,
        request: Request,
        workspace_id: int,
        operation_id: int,
        payload: OperationReject,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.OperationService.reject(
            operation_id=operation_id,
            user_id=user_id,
            reason=payload.reason,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/{workspace_id}/operations")
    @Shield.need(
        name="workspaces.operations.read",
        action="read",
        type="endpoint",
        description="Lista las operaciones del workspace con su estado auditable.",
    )
    async def list_operations(
        self,
        request: Request,
        workspace_id: int,
        status: str | None = None,
        after: int | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.OperationService.list_operations(
            workspace_id=workspace_id,
            user_id=user_id,
            status=status,
            after_id=after,
            limit=limit,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
