"""Ciclo de vida de sesión y durabilidad de escrituras (spec 014-fix).

Contratos cubiertos:
1. `SessionAsync` con expire_on_commit=False (atributos vivos tras commit).
2. `get_async_db` cierra con rollback: las escrituras flush-only NO duran —
   por eso los repositorios consolidan vía `.save(db)` (auto_commit).
3. Regresión clave: `UsersMetaRepository.upsert_value` persiste y es visible
   desde una SESIÓN DISTINTA (fallaría si volviera a ser flush-only).
"""

import sys

sys.path.insert(0, r"C:\Users\elies\OneDrive\Documents\Projects\finance-frontiers-app")

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import core.database.drivers.postgres.async_connection as ac
from core.database.drivers.postgres.async_connection import get_async_db
from src.modules.users.meta.models import MetaUsers
from src.modules.users.meta.models import MetaUsers
from src.modules.users.meta.repository import UsersMetaRepository


async def _sqlite_engine():
    eng = create_async_engine("sqlite+aiosqlite://")
    async with eng.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: MetaUsers.__table__.create(sync_conn, checkfirst=True)
        )
    return eng


class TestSessionLifecycle:
    def test_sessionmaker_no_expire_on_commit(self):
        kw = getattr(ac.SessionAsync, "kw", {})
        assert kw.get("expire_on_commit") is False

    @pytest.mark.asyncio
    async def test_get_async_db_rolls_back_uncommitted(self):
        eng = create_async_engine("sqlite+aiosqlite://")
        async with eng.begin() as c:
            await c.execute(text("create table t (id integer primary key)"))
        monkey_session = async_sessionmaker(eng)
        original = ac.SessionAsync
        ac.SessionAsync = monkey_session

        agen = get_async_db()
        db = await agen.__anext__()
        await db.execute(text("insert into t values (1)"))
        await agen.aclose()          # teardown: rollback (sin commit explícito)

        ac.SessionAsync = original
        assert await _count_t(eng) == 0
        await eng.dispose()


async def _count_t(eng) -> int:
    async with async_sessionmaker(eng)() as s:
        return (await s.execute(text("select count(*) from t"))).scalar_one()


class TestUpsertDurability:
    """Regresión: flush-only hacía la fila invisible desde otras sesiones."""

    @pytest.mark.asyncio
    async def test_upsert_value_persists_across_sessions(self):
        eng = await _meta_engine()
        sm = async_sessionmaker(eng, expire_on_commit=False)

        # Sesión A: escribir vía repositorio (commit dentro del método)
        repo = UsersMetaRepository()
        async with sm() as db_a:
            await repo.upsert_value("binance_api_key", "gAAAAAfake", 7, db=db_a)

        # Sesión B (independiente): debe VER la fila
        async with sm() as db_b:
            found = await repo.get_by_key_and_user("binance_api_key", 7, db=db_b)

        assert found is not None
        assert found.value == "gAAAAAfake"

        # Update también dura
        async with sm() as db_c:
            await repo.upsert_value("binance_api_key", "gAAAAArotated", 7, db=db_c)
        async with sm() as db_d:
            again = await repo.get_by_key_and_user("binance_api_key", 7, db=db_d)
            assert again.value == "gAAAAArotated"

        await eng.dispose()


async def _meta_engine():
    """Engine SQLite con SOLO la tabla meta_users (hermético, sin red)."""
    eng = create_async_engine("sqlite+aiosqlite://")
    async with eng.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: MetaUsers.__table__.create(sync_conn, checkfirst=True)
        )
    return eng


class TestDetachedReadRegression:
    """Reproduce el crash de Bot Tester: leer .value/.ref_user de un ORM
    MetaUsers DESPUÉS del teardown de get_async_db (rollback+close expiran
    y detached-izan la instancia) → DetachedInstanceError.
    Con el fix, los repos retornan Schema plano → lectura segura."""

    @pytest.mark.asyncio
    async def test_meta_read_survives_dependency_teardown(self, monkeypatch):
        import core.database.drivers.postgres.async_connection as ac

        eng = await _meta_engine()
        monkeypatch.setattr(ac, "SessionAsync", async_sessionmaker(eng))
        repo = UsersMetaRepository()

        # seed en sesión directa
        async with ac.SessionAsync() as s:
            from src.modules.users.meta.models import MetaUsers as M

            s.add(M(key="binance_api_key", value="gAAAAAseed", ref_user=1))
            await s.commit()

        # teardown REAL de dependencia: aclose dispara GeneratorExit → rollback+close
        agen = get_async_db()
        db = await agen.__anext__()
        row = await repo.get_by_key_and_user("binance_api_key", 1, db=db)
        await agen.aclose()

        # post-teardown: el SCHEMA sigue legible (el ORM crudo habría explotado)
        assert row is not None
        assert row.value == "gAAAAAseed"
        await eng.dispose()
