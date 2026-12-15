"""Repositorio de Actor sobre una base real: varios Actors por User.

La unicidad por ``(workspace_id, user_id)`` ya no existe: un User puede
definir varios Actors en el mismo Workspace y cada uno conserva su id.
"""

from typing import cast

import pytest
from sqlalchemy import Table, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.workspaces.actor.models import ActorProfile
from src.modules.workspaces.actor.repository import ActorRepository

WORKSPACE_ID = 7
USER_ID = 1


@pytest.fixture
async def actor_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(cast(Table, ActorProfile.__table__).create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as db:
        yield db
    await engine.dispose()


async def create_two_actors(db):
    repository = ActorRepository()
    first = await repository.create_actor_profile(
        WORKSPACE_ID,
        USER_ID,
        "Analista de operaciones",
        "Trabaja con el pipeline de datos.",
        db=db,
    )
    second = await repository.create_actor_profile(
        WORKSPACE_ID,
        USER_ID,
        "Revisor de conocimiento",
        "Revisa definiciones y decisiones.",
        db=db,
    )
    return repository, first, second


@pytest.mark.asyncio
async def test_one_user_can_own_two_actors_with_distinct_stable_ids(actor_db):
    repository, first, second = await create_two_actors(actor_db)

    profiles = await repository.list_actor_profiles_by_user(
        WORKSPACE_ID, USER_ID, db=actor_db
    )

    assert [profile.id for profile in profiles] == [first.id, second.id]
    assert first.id != second.id
    row_count = await actor_db.scalar(
        select(func.count()).select_from(ActorProfile)
    )
    assert row_count == 2

    # Los ids son estables: volver a leer devuelve los mismos perfiles.
    again = await repository.list_actor_profiles_by_user(
        WORKSPACE_ID, USER_ID, db=actor_db
    )
    assert [profile.id for profile in again] == [first.id, second.id]

    # El camino implícito (primera entrada) resuelve el primer Actor por id.
    implicit = await repository.get_actor_profile(WORKSPACE_ID, USER_ID, db=actor_db)
    assert implicit.id == first.id


@pytest.mark.asyncio
async def test_member_summaries_expose_only_id_title_and_user(actor_db):
    repository, _, _ = await create_two_actors(actor_db)

    summaries = await repository.list_actors(WORKSPACE_ID, db=actor_db)

    assert len(summaries) == 2
    assert set(summaries[0].model_dump()) == {
        "id",
        "workspace_id",
        "user_id",
        "title",
    }


@pytest.mark.asyncio
async def test_delete_actor_hides_it_from_active_lists_but_keeps_history(actor_db):
    repository, first, second = await create_two_actors(actor_db)

    deleted = await repository.delete_actor_profile(first.id, db=actor_db)
    profiles = await repository.list_actor_profiles_by_user(
        WORKSPACE_ID, USER_ID, db=actor_db
    )

    assert deleted is not None and deleted.id == first.id
    assert [profile.id for profile in profiles] == [second.id]
    assert await repository.get_actor_profile_title(first.id, db=actor_db) == (
        "Analista de operaciones"
    )


@pytest.mark.asyncio
async def test_partial_update_keeps_the_omitted_field(actor_db):
    repository, first, _ = await create_two_actors(actor_db)

    updated = await repository.update_actor_profile(
        first.id, title="Analista senior", db=actor_db
    )

    assert updated.title == "Analista senior"
    assert updated.knowledge_description == "Trabaja con el pipeline de datos."
