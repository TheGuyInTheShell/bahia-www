import logging
from core.config.settings import settings

logger = logging.getLogger("uvicorn.error")

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DB_USER = str(settings.DB_USER).strip()
DB_PASSWORD = str(settings.DB_PASSWORD).strip()
DB_HOST = str(settings.DB_HOST).strip()
DB_PORT = str(settings.DB_PORT).strip()
DB_NAME = str(settings.DB_NAME).strip()
DEBUG = settings.MODE == "DEVELOPMENT"

# SQLALCHEMY
engineAsync = None


def init_async_engine():
    """Creates the async engine once. Fails fast — no retry loop.
    The app boots regardless; DB health is validated separately via ping_database().
    """
    global engineAsync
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
            # Fail-fast ante caídas del Postgres remoto (WinError 121):
            # sin esto cada request cuelga 30-120s esperando TCP.
            connect_args={"timeout": 5, "command_timeout": 10},
        )
    except Exception as e:
        logger.critical(f"[DB] Engine creation failed: {e}")


init_async_engine()

# expire_on_commit=False: tras un commit los objetos siguen accesibles sin
# refresh (recomendación oficial de SQLAlchemy para apps async — evita
# MissingGreenlet al leer atributos después de commits explícitos).
SessionAsync = async_sessionmaker(engineAsync, expire_on_commit=False)


async def get_async_db():
    """Sesión por request/tarea (solo gestión de recurso).

    NOTA (spec 014-fix): el commit NO vive en el teardown — `aclose()` lanza
    GeneratorExit en el yield y las sentencias posteriores no se ejecutan.
    La durabilidad la garantiza cada escritura vía helpers del modelo
    (`.save(db)` con auto_commit) o commits explícitos del repositorio.
    """
    db = SessionAsync()
    try:
        yield db
    finally:
        await db.rollback()
        await db.close()


async def ping_database() -> None:
    """
    Sends a lightweight `SELECT 1` to verify DB reachability.
    Raises on failure — callers decide whether to abort or continue.
    """
    from sqlalchemy import text

    if engineAsync is None:
        raise RuntimeError("DB engine was never initialised — check startup logs.")

    async with engineAsync.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def warm_up_async_db():
    """Kept for backwards compatibility. Delegates to ping_database()."""
    await ping_database()
