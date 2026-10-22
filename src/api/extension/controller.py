"""Controller API de extensión — manifiestos de dominio para Gemini Web.

Expuesta bajo ``/api/v1/extension`` mediante el auto-router de ``src/api``.
Todas las rutas exigen autenticación JWT (cabecera ``Authorization: Bearer``
o cookie ``access_token``).
"""

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.shield import Shield

from src.api.utils.auth import correlation_id, current_user_id, extract_token
from src.api.utils.errors import api_error
from src.modules.users.services import UsersService

from src.modules.workspaces.extension.services import ExtensionService
from src.modules.workspaces.extension.schemas import DomainManifestQuery


@Shield.register(context="Extension API")
@Services(ExtensionService, UsersService)
class ExtensionController(Controller):
    """Entrega manifiestos de dominio a la extensión web de Gemini.

    La extensión autenticada consulta este endpoint para obtener los
    selectores declarativos y modos de interacción del cliente gemini-web.
    """

    ExtensionService: ExtensionService
    UsersService: UsersService

    @Get("/manifests")
    async def get_manifest(
        self,
        request: Request,
        client: str = Query(..., description="Identificador del cliente web (ej. gemini-web)"),
        domain: str = Query(..., description="Host exacto del dominio (ej. gemini.google.com)"),
        extension_version: str = Query(
            ..., description="Versión de la extensión instalada (SemVer)"
        ),
        db: AsyncSession = Depends(get_async_workspaces_db),
    ):
        """Devuelve el manifiesto de dominio para el cliente/dominio/versión solicitados.

        Responde 404 si no hay un manifiesto compatible para el dominio en
        ninguno de los workspaces del usuario autenticado.
        """
        token = extract_token(request)
        if not token:
            return api_error(
                type("AuthError", (), {"code": "UNAUTHENTICATED", "message": "Missing or invalid token"})(),
                correlation_id(request),
                status_code=401,
            )

        try:
            user_id = await current_user_id(request, self.UsersService, db)
        except Exception:
            return api_error(
                type("AuthError", (), {"code": "UNAUTHENTICATED", "message": "Not authenticated"})(),
                correlation_id(request),
                status_code=401,
            )

        query = DomainManifestQuery(
            client=client,
            domain=domain,
            extension_version=extension_version,
        )

        result, error = await self.ExtensionService.get_manifest(
            query=query, user_id=user_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))

        return result.model_dump(mode="json")
