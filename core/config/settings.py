import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

#get port from env uvicorn command
PORT = os.getenv("PORT", 8000)

# Raíz del proyecto (core/config/settings.py → parents[2])
BASE_DIR = Path(__file__).resolve().parents[2]

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class OAuthConfidentialClient(BaseModel):
    client_secret: SecretStr = Field(min_length=32)
    redirect_uris: list[str]
    token_endpoint_auth_method: Literal[
        "client_secret_post", "client_secret_basic"
    ] = "client_secret_post"


class Settings(BaseSettings):

    # URL Configuration
    URL: str = f"http://localhost:{PORT}"

    # JWT Configuration
    JWT_KEY: str = "change_this_jwt_key"
    JWT_ALG: str = "HS256"

    # OAuth public clients; comma-separated IDs per client class. Extension
    # redirect URIs are separately allowlisted for each environment.
    AUTH_EXTENSION_CLIENT_ID: str = "bahia-extension"
    AUTH_EXTENSION_REDIRECT_URIS: str = ""
    AUTH_EXTENSION_ORIGINS: str = ""
    AUTH_DEVICE_CLIENT_IDS: str = "bahia-cli,bahia-mcp"
    AUTH_MCP_CLIENT_ID: str = "https://opencode.ai/oauth/opencode/client.json"
    AUTH_OAUTH_CIMD_ALLOWED_HOSTS: str = "chatgpt.com,opencode.ai"
    AUTH_OAUTH_CONFIDENTIAL_CLIENTS: dict[str, OAuthConfidentialClient] = Field(
        default_factory=dict
    )

    def socket_allowed_origins(self) -> list[str]:
        """Orígenes permitidos por HTTP y por Socket.IO.

        La URL pública y los orígenes de extensión configurados comparten
        una sola lista, sin duplicados ni espacios accidentales.
        """
        extension_origins = [
            origin.strip()
            for origin in self.AUTH_EXTENSION_ORIGINS.split(",")
            if origin.strip()
        ]
        return list(dict.fromkeys([self.URL, *extension_origins]))

    def socket_origin_allowed(self, origin: str | None) -> bool:
        """Decide si un origen puede abrir el socket.

        Además de la lista configurada, un despliegue local acepta el mismo
        loopback en otro puerto: `URL` puede quedar en el puerto por defecto
        mientras el servidor de desarrollo se levanta en otro. En un
        despliegue público no se relaja nada.
        """
        if not origin:
            return False
        if origin in self.socket_allowed_origins():
            return True

        configured = urlparse(self.URL)
        if configured.hostname not in _LOOPBACK_HOSTS:
            return False

        candidate = urlparse(origin)
        return (
            candidate.scheme in {"http", "https"}
            and candidate.hostname in _LOOPBACK_HOSTS
        )

    # Shared encryption secret for automation and bank integration credentials.
    API_KEY_ENC_SECRET: str = "change_me_encryption_secret"

    # Database Configuration
    DB_NAME: str = "postgres"
    DB_USER: str = "postgres"
    DB_PASSWORD: str = "example"
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_DRIVER: str = "turso"
    TURSO_DB_PATH: Path = BASE_DIR / "data" / "local.db"

    # Corpus canónico en Git. Cada workspace tiene su repositorio y el
    # corpus global de Knowledge tiene el suyo. La raíz es la única zona
    # desde la que se puede leer: el localizador rechaza cualquier ruta
    # que no cuelgue de aquí.
    WORKSPACE_REPOS_ROOT: Path = BASE_DIR / "data" / "repos"
    KNOWLEDGE_REPO_REF: str = "knowledge"

    # Panel de administración: número máximo de filas por página y tamaño
    # máximo de un fragmento Markdown que se devuelve en la vista previa.
    ADMIN_PAGE_SIZE: int = 25
    ADMIN_PREVIEW_MAX_CHARS: int = 20000

    # Application Mode
    MODE: str = "PROD"

    # Cookies auth (access_token): activar SOLO cuando la app sirva por HTTPS.
    # Con True sobre HTTP los navegadores descartan el cookie silenciosamente.
    COOKIE_SECURE: bool = False

    # Owner Configuration
    OWNER_USER: str = "admin"
    OWNER_PASS: str = "change_this_password"
    OWNER_EMAIL: str = "example@example.com"

    # Observer Configuration
    OBSERVER_USER: str = "observer"
    OBSERVER_PASS: str = "observer"
    OBSERVER_EMAIL: str = "observer@admin.com"

    # Redis Configuration
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379

    # AI Configuration (Optional)
    OPENAI_API_KEY: str = "sk-..."
    ANTHROPIC_API_KEY: str = "sk-ant-..."
    IA_MODEL_NAME: str = "gpt-4-turbo-preview"

    # imgcdn.dev Configuration
    IMGCDN_API_KEY: str = ""

    # Media / Storage Configuration
    STORAGE_PROVIDER: str = "filesystem"
    MEDIA_ROOT: str = "src/app/web/media"

    # Sync DSN for SQLAlchemyJobStore (psycopg2) — NOT postgresql+asyncpg://
    DATABASE_URL: str = "postgresql://postgres:example@localhost:5432/postgres"

    # Límites de laMessaging. El tamaño máximo de mensaje se mide en
    # caracteres Unicode y es configurable: el valor inicial se alinea al
    # menor modelo conversacional configurado. El backend rechaza el exceso
    # sin truncar ni fraccionar.
    MESSAGE_MAX_CHARS: int = 4000

    # ── Runtime de IA ──────────────────────────────────────────────────────
    # El runtime es síncrono por petición: sin cola, sin workers y sin
    # checkpoint durable. Todo proveedor comparte el mismo límite de
    # intentos y de tiempo.
    LLM_MAX_ATTEMPTS: int = 3
    LLM_TIMEOUT_SECONDS: float = 60.0
    OPERATION_TIMEOUT_SECONDS: float = 120.0

    # Clasificación de intención (JEV).
    JEV_API_KEY: str = ""
    JEV_MODEL: str = ""
    CLASSIFIER_MIN_CONFIDENCE: float = 0.6

    # Trazas de depuración. Apagadas por defecto: cuando se activan,
    # registran los eventos de un flujo con su correlación y, si el evento
    # incluye contenido, un extracto acotado por DEBUG_TRACE_CHARS.
    DEBUG_TRACE: bool = False
    DEBUG_TRACE_CHARS: int = 500

    # Trazas efímeras para el laboratorio de comandos: se entregan por
    # socket solo al usuario que inició el run y nunca se escriben en disco.
    KNOWLEDGE_TEST_TRACE_ENABLED: bool = False

    # Consulta operativa explícita: topes fijados por el backend.
    MAX_QUERY_DESTINATIONS: int = 4
    MAX_QUERY_RESULTS: int = 20

    # Clasificación y embeddings vía OpenRouter.
    OPENROUTER_API_KEY: str = ""

    # Síntesis de respuestas. El modelo por defecto es el de chat configurado
    # en Options (OpenRouter); Gemini queda como adapter alternativo.
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    SYNTHESIS_MAX_TOKENS: int = 2048

    # Embeddings locales multilingües.
    EMBEDDING_MODEL_ID: str = "intfloat/multilingual-e5-small"
    EMBEDDING_MODEL_VERSION: str = "1"
    EMBEDDING_DIMENSIONS: int = 384
    EMBEDDING_MAX_CHARS: int = 800

    # Aprobación adicional del owner para promociones globales. Desactivada
    # por defecto; la administra el backend.
    KNOWLEDGE_ADMIN_APPROVAL_REQUIRED: bool = False
    # Capacidad administrativa global de edición del corpus de Knowledge.
    # Desactivada por defecto.
    KNOWLEDGE_EDITOR_ENABLED: bool = False

    # Rate limiting configurable. Los accesos públicos a búsqueda, mensajes
    # y operaciones de IA se limitan por ventana.
    RATE_LIMIT_SEARCH_REQUESTS: int = 60
    RATE_LIMIT_SEARCH_WINDOW: int = 60
    RATE_LIMIT_MESSAGES_REQUESTS: int = 120
    RATE_LIMIT_MESSAGES_WINDOW: int = 60
    RATE_LIMIT_LLM_REQUESTS: int = 30
    RATE_LIMIT_LLM_WINDOW: int = 60

    # Jobstore del scheduler en SQLite local: evita pausar el event loop con
    # roundtrips síncronos al Postgres remoto en cada ciclo de APScheduler.
    SCHEDULER_JOBSTORE_URL: str = f"sqlite:///{(BASE_DIR / 'scheduler.jobs.sqlite3').as_posix()}"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

# Singleton Instance
settings = Settings()

if settings.MODE == "PROD" and not settings.COOKIE_SECURE:
    import logging

    logging.getLogger("uvicorn.error").critical(
        "[SECURITY] MODE=PROD con COOKIE_SECURE=false: los cookies de auth "
        "(access_token) viajan sin flag Secure. Si la app se sirve por HTTPS, "
        "define COOKIE_SECURE=true en .env."
    )
