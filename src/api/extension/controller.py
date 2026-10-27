"""Controller API de extensión — manifiestos globales de clientes web.

Expuesta bajo ``/api/v1/extension`` mediante el auto-router de ``src/api``.
Todas las rutas exigen autenticación JWT (cabecera ``Authorization: Bearer``
o cookie ``access_token``).
"""

from fastapi import Depends, Query, Request
import hashlib
import json
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.shield import Shield

from src.api.utils.auth import correlation_id, current_user_id, extract_token
from src.api.utils.errors import api_error
from src.modules.users.services import UsersService

from src.modules.platforms.services import PlatformsService


@Shield.register(context="Extension API")
@Services(PlatformsService, UsersService)
class ExtensionController(Controller):
    """Entrega manifiestos globales publicados a la extensión.

    La extensión autenticada consulta este endpoint para obtener los
    selectores declarativos y modos de interacción del cliente gemini-web.
    """

    PlatformsService: PlatformsService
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
        db: AsyncSession = Depends(get_async_db),
    ):
        """Devuelve el manifiesto de dominio para el cliente/dominio/versión solicitados.

        Solo sirve versiones publicadas compatibles con cliente, dominio y
        versión de extensión; la gestión del manifiesto es global/admin.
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

        result, error = await self.PlatformsService.get_published(
            client=client, domain=domain, extension_version=extension_version, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return api_error(
                type("ManifestNotFoundError", (), {
                    "code": "MANIFEST_NOT_FOUND", "message": "No compatible published manifest"
                })(), correlation_id(request), status_code=404,
            )
        manifest = result.manifest
        etag = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        return {"manifest": manifest, "etag": etag, "compatible": True}
