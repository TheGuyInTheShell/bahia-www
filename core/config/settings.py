from pydantic_settings import BaseSettings, SettingsConfigDict
import os
from pathlib import Path

#get port from env uvicorn command
PORT = os.getenv("PORT", 8000)

# Raíz del proyecto (core/config/settings.py → parents[2])
BASE_DIR = Path(__file__).resolve().parents[2]

class Settings(BaseSettings):

    # URL Configuration
    URL: str = f"http://localhost:{PORT}"

    # JWT Configuration
    JWT_KEY: str = "change_this_jwt_key"
    JWT_ALG: str = "HS256"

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
