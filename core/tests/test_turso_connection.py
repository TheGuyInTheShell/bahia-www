import sqlite3

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from core.database.drivers.turso.async_connection import create_turso_async_engine
from core.database.drivers.turso.sync_connection import create_turso_sync_engine


@pytest.mark.asyncio
async def test_turso_async_engine_wraps_sqlite_dbapi(tmp_path):
    database_path = tmp_path / "nested" / "local.db"
    engine = create_turso_async_engine(database_path, dbapi=sqlite3)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.exec_driver_sql(
            "CREATE TABLE parent (id INTEGER PRIMARY KEY)"
        )
        await connection.exec_driver_sql(
            "CREATE TABLE child (id INTEGER PRIMARY KEY, parent_id INTEGER "
            "REFERENCES parent(id))"
        )

    with pytest.raises(IntegrityError):
        async with session_factory.begin() as session:
            await session.execute(
                text("INSERT INTO child (id, parent_id) VALUES (1, 999)")
            )

    async with session_factory.begin() as session:
        await session.execute(text("INSERT INTO parent (id) VALUES (7)"))
        await session.execute(
            text("INSERT INTO child (id, parent_id) VALUES (1, 7)")
        )

    async with engine.connect() as connection:
        result = await connection.exec_driver_sql("SELECT parent_id FROM child")
        assert result.scalar_one() == 7

    await engine.dispose()


@pytest.mark.asyncio
async def test_native_pyturso_async_engine(tmp_path):
    engine = create_turso_async_engine(tmp_path / "native-async.db")

    async with engine.begin() as connection:
        await connection.exec_driver_sql(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
        )
        await connection.exec_driver_sql(
            "INSERT INTO items (id, name) VALUES (1, 'turso')"
        )

    async with engine.connect() as connection:
        result = await connection.exec_driver_sql("SELECT name FROM items")
        assert result.scalar_one() == "turso"

    await engine.dispose()


def test_turso_sync_engine_wraps_sqlite_dbapi(tmp_path):
    database_path = tmp_path / "sync.db"
    engine = create_turso_sync_engine(database_path, dbapi=sqlite3)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE values_table (value INTEGER)")
        connection.exec_driver_sql("INSERT INTO values_table VALUES (42)")
        assert connection.exec_driver_sql(
            "SELECT value FROM values_table"
        ).scalar_one() == 42
    engine.dispose()


def test_native_pyturso_sync_engine(tmp_path):
    engine = create_turso_sync_engine(tmp_path / "native-sync.db")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO items (id, name) VALUES (1, 'turso')"
        )
        assert connection.exec_driver_sql(
            "SELECT name FROM items"
        ).scalar_one() == "turso"
    engine.dispose()
