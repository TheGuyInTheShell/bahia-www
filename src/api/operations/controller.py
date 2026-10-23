"""Controller API: operaciones.

Estado auditable de una operación: qué se pidió, con qué resultado y con
qué código de fallo. Nunca expone razonamiento del modelo ni secretos.
"""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.shield import Shield

from src.api.utils.auth import correlation_id, current_user_id
from src.api.utils.errors import api_error
from src.modules.users.services import UsersService
from src.modules.workspaces.operation.services import OperationService


@Shield.register(context="Operations API")
@Services(UsersService, OperationService)
class OperationsController(Controller):
    UsersService: UsersService
    OperationService: OperationService

    @Get("/{operation_id}")
    @Shield.need(
        name="operations.read",
        action="read",
        type="endpoint",
        description="Estado y resultado auditable de una operación.",
    )
    async def get_operation(
        self,
        request: Request,
        operation_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.OperationService.get_operation(
            operation_id, user_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
