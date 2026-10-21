from pathlib import Path
from types import ModuleType

import aiosqlite
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.config.settings import settings
from .connection import (
    configure_sqlite_engine,
    connect_turso,
    load_turso_dbapi,
    resolve_database_path,
)


def create_turso_async_engine(
    path: str | Path | None = None, *, dbapi: ModuleType | None = None
):
    """Build the standard SQLite async dialect around Turso's DB-API connection.

    aiosqlite supplies SQLAlchemy's supported asyncio bridge; its connector
    creates the underlying Turso connection on the aiosqlite worker thread.
    The optional ``dbapi`` argument keeps this boundary testable with sqlite3.
    """
    database_path = resolve_database_path(path)

    def create_connection():
        database_api = dbapi or load_turso_dbapi()
        connection = aiosqlite.Connection(
            lambda: connect_turso(database_api, database_path),
            iter_chunk_size=64,
        )
        connection.daemon = True
        return connection

    url = URL.create("sqlite+aiosqlite", database=str(database_path))
    engine = create_async_engine(url, async_creator=create_connection)
    configure_sqlite_engine(engine.sync_engine)
    return engine


engineAsync = create_turso_async_engine()
SessionAsync = async_sessionmaker(engineAsync, expire_on_commit=False)

# Second and third engines: the Workspace store and the Knowledge store.
# Independent files, independent sessions, independent credentials: neither
# ever shares a connection with the identity store or with each other.
engineWorkspacesAsync = create_turso_async_engine(settings.WORKSPACES_DB_PATH)
SessionWorkspacesAsync = async_sessionmaker(engineWorkspacesAsync, expire_on_commit=False)

engineKnowledgeAsync = create_turso_async_engine(settings.KNOWLEDGE_DB_PATH)
SessionKnowledgeAsync = async_sessionmaker(engineKnowledgeAsync, expire_on_commit=False)


async def get_async_db():
    db: AsyncSession = SessionAsync()
    try:
        yield db
    finally:
        await db.rollback()
        await db.close()


async def get_async_workspaces_db():
    """Session bound to the Workspace database."""
    db: AsyncSession = SessionWorkspacesAsync()
    try:
        yield db
    finally:
        await db.rollback()
        await db.close()


async def get_async_knowledge_db():
    """Session bound to the Knowledge database."""
    db: AsyncSession = SessionKnowledgeAsync()
    try:
        yield db
    finally:
        await db.rollback()
        await db.close()


async def ping_database() -> None:
    if engineAsync is None:
        raise RuntimeError("Turso engine was not initialized")
    async with engineAsync.connect() as connection:
        await connection.exec_driver_sql("SELECT 1")


async def ping_knowledge_database() -> None:
    if engineKnowledgeAsync is None:
        raise RuntimeError("Knowledge Turso engine was not initialized")
    async with engineKnowledgeAsync.connect() as connection:
        await connection.exec_driver_sql("SELECT 1")


async def ping_workspaces_database() -> None:
    if engineWorkspacesAsync is None:
        raise RuntimeError("Workspaces Turso engine was not initialized")
    async with engineWorkspacesAsync.connect() as connection:
        await connection.exec_driver_sql("SELECT 1")


async def warm_up_async_db() -> None:
    await ping_database()
