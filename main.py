"""
Punto de entrada de la aplicación FastAPI.

Configura la aplicación y auto-registra las rutas de templates, API y
addons usando la librería de auto-registro.
"""

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastmcp.server.auth.providers.jwt import JWTVerifier

from core.lib.register.auto_router_api import auto_router_api
from core.lib.register.auto_router_templates import auto_router_templates
from core.lib.register.plugin_loader import plugin_lifespan
from core.lib.register.extension_loader import load_extensions
from core.lib.register.auto_router_sockets import auto_router_sockets
from core.lib.register.auto_router_partials import auto_router_partials
from core.lib.register.auto_router_mcp import auto_router_mcp
from core.lib.register.mcp import MCPServerConfig
from core.lib.register.addon_loader import load_addons
from core.lib.hooks.lifespan import on_app_init
from core.lib.register.plugin_loader import load_lifespan_modules
from core.lib.register.wrapper_openapi import get_wrapper_openapi
from core.config.settings import settings
from core.lib.debug import RequestTraceMiddleware
from core.lib.i18n import I18nMiddleware, get_i18n_runtime, i18n_context_processor
from src.lifespan.system_personalization import personalization_context_processor

# Lifecycle de dominio no-addon — los addons se registran con load_addons().
load_lifespan_modules()


# ---------------------------------------------------------------------------
# Inicialización de la aplicación FastAPI
# ---------------------------------------------------------------------------

docs_url, redoc_url, openapi_url = get_wrapper_openapi(is_open=False)
version = "v1.1.1"
app: FastAPI = FastAPI(
    title="bah-ia",
    version=version,
    docs_url=docs_url,
    redoc_url=redoc_url,
    openapi_url=openapi_url,
    lifespan=plugin_lifespan,
)

servers: dict[str, MCPServerConfig] = {
    "bahia": {"name": "BahiaMCP", "path": "/mcp/"},
}

_MCP_RESOURCE_METADATA = f"{settings.URL.rstrip('/')}/.well-known/oauth-protected-resource/mcp"
_MCP_RESOURCE_IDENTIFIER = f"{settings.URL.rstrip('/')}/mcp/"


@app.get("/.well-known/oauth-protected-resource/mcp", include_in_schema=False)
async def mcp_protected_resource_metadata():
    return JSONResponse(
        {
            "resource": _MCP_RESOURCE_IDENTIFIER,
            "authorization_servers": [settings.URL.rstrip("/")],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["knowledge.documents.read"],
        }
    )


@app.get("/.well-known/oauth-authorization-server", include_in_schema=False)
async def oauth_authorization_server_metadata():
    base = settings.URL.rstrip("/")
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/api/v1/auth/authorize",
            "token_endpoint": f"{base}/api/v1/auth/token",
            "revocation_endpoint": f"{base}/api/v1/auth/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "resource_parameter_supported": True,
            "token_endpoint_auth_methods_supported": [
                "none",
                "client_secret_post",
                "client_secret_basic",
            ],
            "revocation_endpoint_auth_methods_supported": [
                "none",
                "client_secret_post",
                "client_secret_basic",
            ],
            "scopes_supported": ["knowledge.documents.read"],
            "client_id_metadata_document_supported": True,
        }
    )


@app.middleware("http")
async def mcp_oauth_challenge(request, call_next):
    response = await call_next(request)
    if request.url.path in {"/mcp", "/mcp/"} and response.status_code == 401:
        response.headers["WWW-Authenticate"] = (
            f'Bearer resource_metadata="{_MCP_RESOURCE_METADATA}", '
            'scope="knowledge.documents.read"'
        )
    return response

app.mount("/site-assets", StaticFiles(directory="public"), name="site_assets")


@on_app_init
def init_shield_permissions(app: FastAPI):
    from core.security.shield.shield import Shield
    from core.security.shield.registry import permission_registry
    from core.database import SessionAsync
    from core.database.models_registry import import_models
    from src.modules.permissions.services import PermissionsService
    from src.modules.auth.shields import AuthShieldApi, AuthShieldApp, AuthShieldMCP

    import_models()
    perm_service = PermissionsService()
    # Los scans solo registran resolvers y poblan el registry (callback no-op,
    # mismo patrón que reset_and_resync_shield_permissions). La escritura a BD
    # se dispara UNA sola vez al final: N callbacks concurrentes compiten por
    # los mismos row-locks de permissions y asyncpg lanza TimeoutError.
    Shield.scan(
        path="src/api",
        callback=lambda d: None,
        context="API",
        resolver=AuthShieldApi(),
    )
    Shield.scan(
        path="src/app",
        callback=lambda d: None,
        context="WEB",
        resolver=AuthShieldApp(),
    )
    Shield.scan(
        path="src/mcp",
        callback=lambda d: None,
        context="MCP",
        resolver=AuthShieldMCP(),
    )
    for source_path, source_context in getattr(app.state, "addon_shield_sources", []):
        resolver = AuthShieldApi() if source_context == "API" else AuthShieldApp()
        Shield.scan(
            path=source_path,
            callback=lambda d: None,
            context=source_context,
            resolver=resolver,
        )
    # Sockets (spec 013): permisos type='socket' añadidos por @Shield.socket
    # en tiempo de import; se sincronizan con el árbol completo del registry.
    perm_service.get_shield_sync_callback(sessionAsync=SessionAsync)(
        permission_registry.to_dict()
    )


# Initial load of extensions (e.g. Middlewares)
load_extensions(app)
app.add_middleware(I18nMiddleware, runtime=get_i18n_runtime())
# Último en añadirse: envuelve al resto y ve el estado final de cada petición.
app.add_middleware(RequestTraceMiddleware)


# ---------------------------------------------------------------------------
# Proveedores de templates (Jinja2) por módulo
# ---------------------------------------------------------------------------

app_templates: Jinja2Templates = Jinja2Templates(
    directory="src/app/web",
    context_processors=[i18n_context_processor, personalization_context_processor],
)


# ---------------------------------------------------------------------------
# Auto-registro de rutas
# ---------------------------------------------------------------------------

# App: prefix "" (raíz)
auto_router_templates(
    app=app,
    template_provider=app_templates,
    templates_controllers_path="src/app/templates",
    prefix="",
    statics_prefix="/app-static",
    statics_path="src/app/web/out",
)

auto_router_partials(
    app=app,
    template_provider=app_templates,
    partials_controllers_path="src/app/partials",
    prefix="/partials",
)

# API: prefix /api/v1
auto_router_api(
    app=app,
    controllers_path="src/api",
    prefix="/api/v1",
)

# MCP endpoints use Bahía access tokens; Shield rechecks each session and role.
auto_router_mcp(
    app=app,
    controllers_path="src/mcp",
    servers=servers,
    auth=JWTVerifier(
        public_key=settings.JWT_KEY,
        algorithm=settings.JWT_ALG,
        base_url=settings.URL,
    ),
)

load_addons(
    app=app,
    template_provider=app_templates,
    api_prefix="/api/v1",
)


# ---------------------------------------------------------------------------
# Auto-registro de sockets
# ---------------------------------------------------------------------------

# Sockets: prefix "/ws"
auto_router_sockets(
    app=app,
    sockets_path="src/sockets",
    async_mode="asgi",
    cors_allowed_origins=settings.socket_origin_allowed,
    path="/sio",
    logger=True,
    engineio_logger=True,
    allow_upgrades=True,
)

@app.get("/favicon.ico")
def favicon():
    return FileResponse("public/favicon.ico")
