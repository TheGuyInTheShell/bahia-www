from pathlib import Path
from types import ModuleType

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import scoped_session, sessionmaker

from .connection import (
    configure_sqlite_engine,
    connect_turso,
    load_turso_dbapi,
    resolve_database_path,
)


def create_turso_sync_engine(
    path: str | Path | None = None, *, dbapi: ModuleType | None = None
):
    database_path = resolve_database_path(path)
    url = URL.create("sqlite", database=str(database_path))

    def create_connection():
        database_api = dbapi or load_turso_dbapi()
        return connect_turso(database_api, database_path)

    engine = create_engine(
        url,
        creator=create_connection,
        future=True,
    )
    configure_sqlite_engine(engine)
    return engine


engineSync = create_turso_sync_engine()
SessionSync = sessionmaker(autocommit=False, autoflush=False, bind=engineSync)


def get_sync_db():
    db = scoped_session(SessionSync)
    try:
        yield db
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()
