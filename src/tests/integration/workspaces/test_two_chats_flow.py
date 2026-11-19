"""End-to-end acceptance for two chats in the same Workspace.

Real vs mocked (module docstring):
- REAL: SQLite in-memory database; repositories for Workspace, Membership,
  Actor, Session, Message and Operation; AuthorizationService, SessionService
  and OperationService wired to those real repositories.
- MOCKED: CommandLogService (no-op) to avoid unrelated side effects; socket
  event publication is patched to a no-op to avoid I/O.
- NOT mocked: MessageService (the layer under test) and its collaborators
  above. Repositories are never mocked.
"""

import pytest
from datetime import datetime
from typing import cast
from unittest.mock import AsyncMock, patch

from sqlalchemy import Table, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.workspaces.actor.models import ActorProfile
from src.modules.workspaces.actor.repository import ActorRepository
from src.modules.workspaces.authorization.services import AuthorizationService
from src.modules.workspaces.membership.models import WorkspaceMembership
from src.modules.workspaces.membership.repository import MembershipRepository
from src.modules.workspaces.message.constants import MESSAGE_REQUEST, MESSAGE_RESPONSE
from src.modules.workspaces.message.exceptions import RecipientNotFoundError
from src.modules.workspaces.message.models import Message
from src.modules.workspaces.message.repository import MessageRepository
from src.modules.workspaces.message.schemas import MessageCreate, MessageRead
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.operation.models import Operation
from src.modules.workspaces.operation.repository import OperationRepository
from src.modules.workspaces.operation.services import OperationService
from src.modules.workspaces.session.models import ChatSession
from src.modules.workspaces.session.repository import SessionRepository
from src.modules.workspaces.session.schemas import ChatSessionCreate
from src.modules.workspaces.session.services import SessionService
from src.modules.workspaces.workspace.models import Workspace
from src.modules.workspaces.workspace.repository import WorkspaceRepository

WORKSPACE_ID = 7
USER_A = 1
USER_B = 2
USER_C = 3
ACTOR_A = 10
ACTOR_B = 20


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (Workspace, WorkspaceMembership, ActorProfile, ChatSession, Message, Operation):
            await connection.run_sync(cast(Table, model.__table__).create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        # seed workspace
        ws = Workspace(slug="ws", title="WS", owner_user_id=USER_A)
        await ws.save(session)
        # memberships
        for uid in (USER_A, USER_B, USER_C):
            m = WorkspaceMembership(
                workspace_id=WORKSPACE_ID, user_id=uid,
                capabilities=["read"], status="active",
            )
            await m.save(session)
        # actors
        for uid, aid, title in ((USER_A, ACTOR_A, "Actor A"), (USER_B, ACTOR_B, "Actor B")):
            a = ActorProfile(
                workspace_id=WORKSPACE_ID, user_id=uid, title=title,
                knowledge_description="ctx", entry_requirements="req",
            )
            # force id
            a.id = aid
            await a.save(session)
        await session.commit()
        yield session
    await engine.dispose()


def make_services(db):
    auth = AuthorizationService()
    auth.MembershipRepository = MembershipRepository()
    auth.ActorRepository = ActorRepository()
    auth.WorkspaceRepository = cast(WorkspaceRepository, None)  # not used in message flow
    # WorkspaceRepository not needed; patch get_workspace not called
    session_repo = SessionRepository()
    membership_repo = MembershipRepository()
    message_repo = MessageRepository()
    operation_repo = OperationRepository()
    actor_repo = ActorRepository()

    auth.MembershipRepository = membership_repo
    auth.ActorRepository = actor_repo

    session_service = SessionService()
    session_service.SessionRepository = session_repo
    session_service.AuthorizationService = auth

    operation_service = OperationService()
    operation_service.OperationRepository = operation_repo
    operation_service.AuthorizationService = auth

    cmd_log = AsyncMock()
    cmd_log.record_ingress = AsyncMock(return_value=None)

    msg_service = MessageService()
    msg_service.MessageRepository = message_repo
    msg_service.SessionRepository = session_repo
    msg_service.MembershipRepository = membership_repo
    msg_service.OperationRepository = operation_repo
    msg_service.AuthorizationService = auth
    msg_service.SessionService = session_service
    msg_service.OperationService = operation_service
    msg_service.CommandLogService = cmd_log

    return msg_service, session_service, auth


async def create_extra_actor(db, user_id: int, actor_id: int) -> int:
    actor = ActorProfile(
        workspace_id=WORKSPACE_ID,
        user_id=user_id,
        title=f"Actor {actor_id}",
        knowledge_description="ctx",
        entry_requirements="req",
    )
    actor.id = actor_id
    await actor.save(db)
    await db.commit()
    return actor.id


async def create_session(db, user_id, actor_id):
    svc, session_svc, auth = None, None, None
    # direct via repository is simpler but service validates; use service
    msg_service, session_service, auth = make_services(db)
    payload = ChatSessionCreate(actor_profile_id=actor_id, kind="user")
    session, err = await session_service.create_session(WORKSPACE_ID, user_id, payload, db=db)
    assert err is None, err
    return session


@pytest.mark.asyncio
async def test_two_users_create_actors_and_sessions(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    assert sa.id != sb.id
    assert sa.actor_profile_id == ACTOR_A
    assert sb.actor_profile_id == ACTOR_B


@pytest.mark.asyncio
async def test_send_message_persisted_with_actor_and_session_ids(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    msg_service, _, _ = make_services(db)
    payload = MessageCreate(
        session_id=sa.id, recipient_session_id=sb.id, text="hola"
    )
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        result, err = await msg_service.send_message(
            WORKSPACE_ID, USER_A, payload, db=db
        )
    assert err is None
    assert result.session_id == sa.id
    assert result.recipient_session_id == sb.id
    assert result.sender_actor_id == ACTOR_A
    assert result.recipient_actor_id == ACTOR_B
    # persisted
    row = await db.get(Message, result.id)
    assert row is not None
    assert row.body == "hola"


@pytest.mark.asyncio
async def test_history_both_sessions_contain_message_third_does_not(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    sc = await create_session(db, USER_C, None) if False else None
    # user C needs an actor; create one
    # add actor for C
    ca = ActorProfile(workspace_id=WORKSPACE_ID, user_id=USER_C, title="Actor C",
                      knowledge_description="ctx", entry_requirements="req")
    ca.id = 30
    await ca.save(db)
    await db.commit()
    sc = await create_session(db, USER_C, 30)

    msg_service, _, _ = make_services(db)
    payload = MessageCreate(session_id=sa.id, recipient_session_id=sb.id, text="hola")
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        result, err = await msg_service.send_message(WORKSPACE_ID, USER_A, payload, db=db)
    assert err is None

    # history for A
    page_a, err = await msg_service.list_messages(WORKSPACE_ID, USER_A, session_id=sa.id, db=db)
    assert err is None
    assert any(m.id == result.id for m in page_a.items)
    # history for B (unscoped? B participated as recipient; scoped to sb session)
    page_b, err = await msg_service.list_messages(WORKSPACE_ID, USER_B, session_id=sb.id, db=db)
    assert err is None
    assert any(m.id == result.id for m in page_b.items)
    # third user's session does not contain
    page_c, err = await msg_service.list_messages(WORKSPACE_ID, USER_C, session_id=sc.id, db=db)
    assert err is None
    assert not any(m.id == result.id for m in page_c.items)


@pytest.mark.asyncio
async def test_unscoped_history_only_caller_participating(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    msg_service, _, _ = make_services(db)
    payload = MessageCreate(session_id=sa.id, recipient_session_id=sb.id, text="hola")
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        await msg_service.send_message(WORKSPACE_ID, USER_A, payload, db=db)
    # unscoped for B returns the message (B participated)
    page_b, err = await msg_service.list_messages(WORKSPACE_ID, USER_B, db=db)
    assert err is None
    assert len(page_b.items) == 1
    # unscoped for C (no participation) returns none
    ca = ActorProfile(workspace_id=WORKSPACE_ID, user_id=USER_C, title="Actor C",
                      knowledge_description="ctx", entry_requirements="req")
    ca.id = 30
    await ca.save(db)
    await db.commit()
    sc = await create_session(db, USER_C, 30)
    page_c, err = await msg_service.list_messages(WORKSPACE_ID, USER_C, db=db)
    assert err is None
    assert page_c.items == []


@pytest.mark.asyncio
async def test_idempotent_replay_returns_same_message_id(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    msg_service, _, _ = make_services(db)
    payload = MessageCreate(session_id=sa.id, recipient_session_id=sb.id, text="hola")
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        r1, e1 = await msg_service.send_message(
            WORKSPACE_ID, USER_A, payload, idempotency_key="k1", db=db
        )
        r2, e2 = await msg_service.send_message(
            WORKSPACE_ID, USER_A, payload, idempotency_key="k1", db=db
        )
    assert e1 is None and e2 is None
    assert r1.id == r2.id
    # no duplicate
    count = await db.scalar(select(func.count()).select_from(Message))
    assert count == 1


@pytest.mark.asyncio
async def test_revoked_membership_rejected(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    # revoke B
    m = await db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == WORKSPACE_ID,
            WorkspaceMembership.user_id == USER_B,
        )
    )
    m.status = "left"
    await db.commit()

    msg_service, _, _ = make_services(db)
    payload = MessageCreate(session_id=sa.id, recipient_session_id=sb.id, text="hola")
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        result, err = await msg_service.send_message(WORKSPACE_ID, USER_A, payload, db=db)
    assert result is None
    # recipient revoked -> RecipientNotFoundError
    assert isinstance(err, RecipientNotFoundError)


@pytest.mark.asyncio
async def test_actor_not_belonging_rejected(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    # make sb's actor belong to A by tampering? Instead test sender session with wrong actor ownership:
    # Create a session for A but with B's actor id (impersonation) via repository bypass
    bad = ChatSession(
        workspace_id=WORKSPACE_ID, owner_user_id=USER_A, actor_profile_id=ACTOR_B,
        kind="user", status="active",
    )
    await bad.save(db)
    await db.commit()
    msg_service, _, _ = make_services(db)
    payload = MessageCreate(session_id=bad.id, recipient_session_id=sb.id, text="hola")
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        result, err = await msg_service.send_message(WORKSPACE_ID, USER_A, payload, db=db)
    assert result is None
    # sender actor doesn't belong -> ActorImpersonationError
    from src.modules.workspaces.authorization.exceptions import ActorImpersonationError
    assert isinstance(err, ActorImpersonationError)


async def send_request(
    msg_service, db, sender_session, recipient_session, text="¿contexto?"
):
    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        return await msg_service.send_message(
            WORKSPACE_ID,
            sender_session.owner_user_id,
            MessageCreate(
                session_id=sender_session.id,
                recipient_session_id=recipient_session.id,
                text=text,
            ),
            db=db,
        )


@pytest.mark.asyncio
async def test_a_request_generates_a_correlation_and_the_response_links_to_it(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    msg_service, _, _ = make_services(db)

    request, err = await send_request(msg_service, db, sa, sb)
    assert err is None
    assert request.kind == MESSAGE_REQUEST
    assert request.correlation_id is not None
    row = await db.get(Message, request.id)
    assert row.correlation_id == request.correlation_id
    assert row.kind == MESSAGE_REQUEST

    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        response, err = await msg_service.send_message(
            WORKSPACE_ID,
            USER_B,
            MessageCreate(
                session_id=sb.id,
                recipient_session_id=sa.id,
                text="respuesta",
                correlation_id=request.correlation_id,
            ),
            db=db,
        )

    assert err is None
    assert response.kind == MESSAGE_RESPONSE
    assert response.correlation_id == request.correlation_id
    assert response.session_id == sb.id
    assert response.recipient_session_id == sa.id
    count = await db.scalar(select(func.count()).select_from(Message))
    assert count == 2


@pytest.mark.asyncio
async def test_an_unknown_correlation_is_rejected_and_not_persisted(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    msg_service, _, _ = make_services(db)

    request, err = await send_request(msg_service, db, sa, sb)
    assert err is None

    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        response, err = await msg_service.send_message(
            WORKSPACE_ID,
            USER_B,
            MessageCreate(
                session_id=sb.id,
                recipient_session_id=sa.id,
                text="respuesta",
                correlation_id="desconocida",
            ),
            db=db,
        )

    assert response is None
    assert isinstance(err, RecipientNotFoundError)
    count = await db.scalar(select(func.count()).select_from(Message))
    assert count == 1


@pytest.mark.asyncio
async def test_a_response_from_a_non_recipient_session_is_rejected(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    extra_actor = await create_extra_actor(db, USER_B, 21)
    sb_other = await create_session(db, USER_B, extra_actor)
    msg_service, _, _ = make_services(db)

    request, err = await send_request(msg_service, db, sa, sb)
    assert err is None

    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        response, err = await msg_service.send_message(
            WORKSPACE_ID,
            USER_B,
            MessageCreate(
                session_id=sb_other.id,
                recipient_session_id=sa.id,
                text="respuesta",
                correlation_id=request.correlation_id,
            ),
            db=db,
        )

    assert response is None
    assert isinstance(err, RecipientNotFoundError)
    count = await db.scalar(select(func.count()).select_from(Message))
    assert count == 1


@pytest.mark.asyncio
async def test_a_response_to_a_non_sender_session_is_rejected(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    extra_actor = await create_extra_actor(db, USER_A, 11)
    sa_other = await create_session(db, USER_A, extra_actor)
    sb = await create_session(db, USER_B, ACTOR_B)
    msg_service, _, _ = make_services(db)

    request, err = await send_request(msg_service, db, sa, sb)
    assert err is None

    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        response, err = await msg_service.send_message(
            WORKSPACE_ID,
            USER_B,
            MessageCreate(
                session_id=sb.id,
                recipient_session_id=sa_other.id,
                text="respuesta",
                correlation_id=request.correlation_id,
            ),
            db=db,
        )

    assert response is None
    assert isinstance(err, RecipientNotFoundError)
    count = await db.scalar(select(func.count()).select_from(Message))
    assert count == 1


@pytest.mark.asyncio
async def test_a_correlation_from_another_workspace_is_not_accepted(db):
    sa = await create_session(db, USER_A, ACTOR_A)
    sb = await create_session(db, USER_B, ACTOR_B)
    foreign = Message(
        workspace_id=WORKSPACE_ID + 1,
        session_id=sa.id,
        sender_user_id=USER_A,
        sender_actor_id=ACTOR_A,
        recipient_session_id=sb.id,
        recipient_actor_id=ACTOR_B,
        body="pregunta ajena",
        language="en",
        kind=MESSAGE_REQUEST,
        correlation_id="corr-ajena",
        status="persisted",
    )
    await foreign.save(db)
    await db.commit()
    msg_service, _, _ = make_services(db)

    with patch("src.modules.workspaces.message.services.publish_workspace_event"):
        response, err = await msg_service.send_message(
            WORKSPACE_ID,
            USER_B,
            MessageCreate(
                session_id=sb.id,
                recipient_session_id=sa.id,
                text="respuesta",
                correlation_id="corr-ajena",
            ),
            db=db,
        )

    assert response is None
    assert isinstance(err, RecipientNotFoundError)
    count = await db.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.workspace_id == WORKSPACE_ID)
    )
    assert count == 0
