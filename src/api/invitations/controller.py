"""Controller API: canje de invitaciones.

Superficie separada porque el canje no ocurre dentro de un workspace: es
el paso que da acceso a él. El token viaja en el cuerpo y no se persiste
en claro.
"""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Post
from core.lib.decorators.services import Services
from core.lib.http.errors import api_error, correlation_id
from core.lib.register import Controller
from core.security.shield import Shield

from src.modules.workspaces.actor.schemas import ActorProfileWrite
from src.modules.users.services import UsersService
from src.modules.workspaces.invitation.schemas import InvitationRedeem
from src.modules.workspaces.invitation.services import InvitationService


@Shield.register(context="Invitations API")
@Services(UsersService, InvitationService)
class InvitationsController(Controller):
    UsersService: UsersService
    InvitationService: InvitationService

    @Post("/redeem")
    @Shield.need(
        name="invitations.redeem",
        action="create",
        type="endpoint",
        description="Canjea una invitación privada y crea la membresía.",
    )
    async def redeem_invitation(
        self,
        request: Request,
        payload: InvitationRedeem,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.InvitationService.redeem_invitation(
            payload.token,
            user_id,
            ActorProfileWrite(
                title=payload.title,
                knowledge_description=payload.knowledge_description,
            ),
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
