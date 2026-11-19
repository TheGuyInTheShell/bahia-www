"""Repositorio de sesiones destinatarias sobre una base real.

El catálogo cruza sesiones, Actors y membresías actuales. Solo entran
sesiones activas, no borradas, cuyo dueño conserva la membresía y cuyo Actor
sigue siendo válido para ese Workspace y ese dueño.
"""

from typing import cast

import pytest
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.workspaces.actor.models import ActorProfile
from src.modules.workspaces.membership.models import WorkspaceMembership
from src.modules.workspaces.session.models import ChatSession
from src.modules.workspaces.session.repository import SessionRepository

WORKSPACE_ID = 7
OTHER_WORKSPACE_ID = 8
USER_ID = 1
OTHER_USER_ID = 2


@pytest.fixture
async def session_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(cast(Table, ActorProfile.__table__).create)
        await connection.run_sync(cast(Table, WorkspaceMembership.__table__).create)
        await connection.run_sync(cast(Table, ChatSession.__table__).create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as db:
        yield db
    await engine.dispose()


async def add_actor(
    db,
    *,
    workspace_id: int = WORKSPACE_ID,
    user_id: int = USER_ID,
    title: str = "Analista de operaciones",
    knowledge_description: str = "Contexto de prueba.",
    is_deleted: bool = False,
) -> ActorProfile:
    row = ActorProfile(
        workspace_id=workspace_id,
        user_id=user_id,
        title=title,
        knowledge_description=knowledge_description,
        entry_requirements="",
        is_deleted=is_deleted,
    )
    await row.save(db)
    return row


async def add_membership(
    db,
    *,
    workspace_id: int = WORKSPACE_ID,
    user_id: int = USER_ID,
    status: str = "active",
    is_deleted: bool = False,
) -> WorkspaceMembership:
    row = WorkspaceMembership(
        workspace_id=workspace_id,
        user_id=user_id,
        capabilities=["read"],
        status=status,
        is_deleted=is_deleted,
    )
    await row.save(db)
    return row


async def add_session(
    db,
    *,
    workspace_id: int = WORKSPACE_ID,
    owner_user_id: int = USER_ID,
    actor_profile_id: int | None,
    status: str = "active",
    is_deleted: bool = False,
) -> ChatSession:
    row = ChatSession(
        workspace_id=workspace_id,
        owner_user_id=owner_user_id,
        actor_profile_id=actor_profile_id,
        kind="user",
        status=status,
        is_deleted=is_deleted,
    )
    await row.save(db)
    return row


def entry_ids(entries) -> list[int]:
    return [entry.session_id for entry in entries]


class TestRecipientCatalogRepository:
    @pytest.mark.asyncio
    async def test_catalog_joins_sessions_actors_and_current_memberships(self, session_db):
        me = await add_actor(
            session_db,
            user_id=USER_ID,
            title="Analista",
            knowledge_description="Coordina operaciones.",
        )
        await add_membership(session_db, user_id=USER_ID)
        mine = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=me.id
        )

        reviewer = await add_actor(
            session_db,
            user_id=OTHER_USER_ID,
            title="Revisor",
            knowledge_description="Revisa conocimiento.",
        )
        await add_membership(session_db, user_id=OTHER_USER_ID)
        theirs = await add_session(
            session_db, owner_user_id=OTHER_USER_ID, actor_profile_id=reviewer.id
        )

        entries = await SessionRepository().list_recipient_sessions(
            WORKSPACE_ID, db=session_db
        )

        assert entry_ids(entries) == [mine.id, theirs.id]
        assert [(entry.actor_id, entry.actor_title) for entry in entries] == [
            (me.id, "Analista"),
            (reviewer.id, "Revisor"),
        ]
        assert [entry.knowledge_description for entry in entries] == [
            "Coordina operaciones.",
            "Revisa conocimiento.",
        ]
        assert [entry.user_id for entry in entries] == [USER_ID, OTHER_USER_ID]
        assert all(entry.created_at is not None for entry in entries)
        assert set(entries[0].model_dump()) == {
            "session_id",
            "actor_id",
            "actor_title",
            "knowledge_description",
            "user_id",
            "created_at",
        }

    @pytest.mark.asyncio
    async def test_catalog_exposes_the_actor_knowledge_description(self, session_db):
        actor = await add_actor(
            session_db,
            title="Analista",
            knowledge_description="Analiza el pipeline y sus incidencias.",
        )
        await add_membership(session_db)
        session = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=actor.id
        )

        entries = await SessionRepository().list_recipient_sessions(
            WORKSPACE_ID, db=session_db
        )

        assert len(entries) == 1
        assert entries[0].session_id == session.id
        assert (
            entries[0].knowledge_description
            == "Analiza el pipeline y sus incidencias."
        )

    @pytest.mark.asyncio
    async def test_catalog_excludes_closed_and_deleted_sessions(self, session_db):
        actor = await add_actor(session_db)
        await add_membership(session_db)
        active = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=actor.id
        )
        await add_session(
            session_db,
            owner_user_id=USER_ID,
            actor_profile_id=actor.id,
            status="closed",
        )
        await add_session(
            session_db,
            owner_user_id=USER_ID,
            actor_profile_id=actor.id,
            is_deleted=True,
        )

        entries = await SessionRepository().list_recipient_sessions(
            WORKSPACE_ID, db=session_db
        )

        assert entry_ids(entries) == [active.id]

    @pytest.mark.asyncio
    async def test_catalog_excludes_revoked_or_deleted_memberships(self, session_db):
        revoked_actor = await add_actor(session_db, user_id=3, title="Revocado")
        await add_membership(session_db, user_id=3, status="left")
        await add_session(
            session_db, owner_user_id=3, actor_profile_id=revoked_actor.id
        )

        deleted_actor = await add_actor(session_db, user_id=4, title="Borrado")
        await add_membership(session_db, user_id=4, is_deleted=True)
        await add_session(
            session_db, owner_user_id=4, actor_profile_id=deleted_actor.id
        )

        without_membership = await add_actor(
            session_db, user_id=5, title="Sin membresía"
        )
        await add_session(
            session_db, owner_user_id=5, actor_profile_id=without_membership.id
        )

        entries = await SessionRepository().list_recipient_sessions(
            WORKSPACE_ID, db=session_db
        )

        assert entries == []

    @pytest.mark.asyncio
    async def test_catalog_excludes_sessions_without_a_valid_actor(self, session_db):
        await add_membership(session_db)

        # La sesión no selecciona Actor.
        await add_session(session_db, owner_user_id=USER_ID, actor_profile_id=None)

        # El Actor está borrado.
        deleted_actor = await add_actor(
            session_db, user_id=USER_ID, is_deleted=True
        )
        await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=deleted_actor.id
        )

        # El Actor pertenece a otra cuenta.
        foreign_actor = await add_actor(
            session_db, user_id=OTHER_USER_ID, title="Ajeno"
        )
        await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=foreign_actor.id
        )

        # El Actor pertenece a otro Workspace.
        other_workspace_actor = await add_actor(
            session_db, workspace_id=OTHER_WORKSPACE_ID, user_id=USER_ID
        )
        await add_session(
            session_db,
            owner_user_id=USER_ID,
            actor_profile_id=other_workspace_actor.id,
        )

        entries = await SessionRepository().list_recipient_sessions(
            WORKSPACE_ID, db=session_db
        )

        assert entries == []

    @pytest.mark.asyncio
    async def test_catalog_is_deterministic_and_scoped_to_the_workspace(self, session_db):
        actor = await add_actor(session_db)
        await add_membership(session_db)
        first = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=actor.id
        )
        second = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=actor.id
        )

        other_actor = await add_actor(
            session_db,
            workspace_id=OTHER_WORKSPACE_ID,
            user_id=USER_ID,
        )
        await add_membership(session_db, workspace_id=OTHER_WORKSPACE_ID)
        await add_session(
            session_db,
            workspace_id=OTHER_WORKSPACE_ID,
            owner_user_id=USER_ID,
            actor_profile_id=other_actor.id,
        )

        entries = await SessionRepository().list_recipient_sessions(
            WORKSPACE_ID, db=session_db
        )

        assert entry_ids(entries) == [first.id, second.id]


class TestActiveSessionLookup:
    @pytest.mark.asyncio
    async def test_returns_the_newest_active_session_for_an_actor(self, session_db):
        actor = await add_actor(session_db)
        first = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=actor.id
        )
        newest = await add_session(
            session_db, owner_user_id=USER_ID, actor_profile_id=actor.id
        )
        await add_session(
            session_db,
            owner_user_id=USER_ID,
            actor_profile_id=actor.id,
            status="closed",
        )

        found = await SessionRepository().get_active_session_for_actor(
            WORKSPACE_ID, USER_ID, actor.id, db=session_db
        )

        assert found is not None
        assert found.id == newest.id
        assert found.id != first.id

    @pytest.mark.asyncio
    async def test_does_not_return_a_session_from_another_actor_or_user(self, session_db):
        actor = await add_actor(session_db)
        other_actor = await add_actor(session_db, user_id=OTHER_USER_ID)
        await add_session(
            session_db, owner_user_id=OTHER_USER_ID, actor_profile_id=other_actor.id
        )

        found = await SessionRepository().get_active_session_for_actor(
            WORKSPACE_ID, USER_ID, actor.id, db=session_db
        )

        assert found is None
