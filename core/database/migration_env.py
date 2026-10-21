"""Shared Alembic environment for the three independent registries.

The backend stores relational data in three databases with their own
credentials, sessions and metadata registries:

- **identity** — users, roles, permissions, options, media, automations.
- **workspaces** — workspaces, memberships, actors, sessions, messages,
  audit trail and the workspace-scoped index.
- **knowledge** — area catalogue, global references, relations and the
  global index.

Each one has its own Alembic environment (``core/migrations``,
``core/migrations_workspaces`` and ``core/migrations_knowledge``) because
Alembic applies a revision chain to a single database. Run them with:

    alembic upgrade head                     # identity
    alembic -n workspaces upgrade head        # workspaces
    alembic -n knowledge upgrade head         # knowledge
"""

import asyncio
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from core.config.settings import settings
from core.database.models_registry import import_models

# The registry a given environment targets.
IDENTITY = "identity"
WORKSPACES = "workspaces"
KNOWLEDGE = "knowledge"


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _ensure_path() -> None:
    root = str(_project_root())
    if root not in sys.path:
        sys.path.append(root)


def _database_url(kind: str) -> str:
    """Connection URL for the requested registry."""
    if settings.DB_DRIVER.strip().casefold() == "postgres":
        names = {
            IDENTITY: settings.DB_NAME,
            WORKSPACES: settings.WORKSPACES_DB_NAME,
            KNOWLEDGE: settings.KNOWLEDGE_DB_NAME,
        }
        name = names[kind]
        return (
            f"postgresql+asyncpg://{settings.DB_USER}:{settings.DB_PASSWORD}"
            f"@{settings.DB_HOST}:{settings.DB_PORT}/{name}"
        )

    paths = {
        IDENTITY: settings.TURSO_DB_PATH,
        WORKSPACES: settings.WORKSPACES_DB_PATH,
        KNOWLEDGE: settings.KNOWLEDGE_DB_PATH,
    }
    database_path = Path(paths[kind]).expanduser()
    if not database_path.is_absolute():
        database_path = _project_root() / database_path
    database_path = database_path.resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{database_path.as_posix()}"


def _target_metadata(kind: str):
    """Metadata registry that owns the tables of the requested database."""
    from core.database.drivers.postgres.base import (
        KnowledgeBaseAsync,
        VanillaBaseAsync,
        WorkspacesBaseAsync,
    )

    registries = {
        IDENTITY: VanillaBaseAsync,
        WORKSPACES: WorkspacesBaseAsync,
        KNOWLEDGE: KnowledgeBaseAsync,
    }
    return registries[kind].metadata


def run_migrations(kind: str) -> None:
    """Configure the Alembic context for one registry and run its chain."""
    _ensure_path()

    config = context.config

    if config.config_file_name is not None:
        fileConfig(config.config_file_name)

    import_models()

    db_url = _database_url(kind)
    config.set_main_option("sqlalchemy.url", db_url)
    target_metadata = _target_metadata(kind)
    is_sqlite = db_url.startswith("sqlite")

    def run_migrations_offline() -> None:
        context.configure(
            url=db_url,
            target_metadata=target_metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
            render_as_batch=is_sqlite,
        )
        with context.begin_transaction():
            context.run_migrations()

    def do_run_migrations(connection: Connection) -> None:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()

    async def run_async_migrations() -> None:
        connectable = async_engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
        )
        async with connectable.connect() as connection:
            await connection.run_sync(do_run_migrations)
        await connectable.dispose()

    if context.is_offline_mode():
        run_migrations_offline()
    else:
        asyncio.run(run_async_migrations())
