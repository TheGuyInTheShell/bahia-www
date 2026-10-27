import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.config.settings import settings

logger = logging.getLogger("uvicorn.error")

DB_USER = str(settings.DB_USER).strip()
DB_PASSWORD = str(settings.DB_PASSWORD).strip()
DB_HOST = str(settings.DB_HOST).strip()
DB_PORT = str(settings.DB_PORT).strip()
DB_NAME = str(settings.DB_NAME).strip()
DEBUG = settings.MODE == "DEVELOPMENT"

try:
    engineAsync = create_async_engine(
        url=f"postgresql+asyncpg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}",
        echo=DEBUG,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
        pool_use_lifo=True,
        connect_args={"timeout": 5, "command_timeout": 10},
    )
except Exception as exc:
    logger.critical(f"[DB] Engine creation failed: {exc}")
    raise

SessionAsync = async_sessionmaker(engineAsync, expire_on_commit=False)


async def get_async_db():
    """Yield one request/task-scoped session for the shared database."""
    db = SessionAsync()
    try:
        yield db
    finally:
        await db.rollback()
        await db.close()


async def ping_database() -> None:
    async with engineAsync.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def warm_up_async_db() -> None:
    await ping_database()
