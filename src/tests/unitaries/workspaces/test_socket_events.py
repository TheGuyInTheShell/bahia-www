"""Canal de notificación por Socket.IO.

Socket es un canal, no la fuente canónica: el mensaje se persiste antes de
emitir. La entrega se dirige a las salas de las dos sesiones participantes;
el cuerpo nunca se difunde a toda la sala del Workspace. Una suscripción a
una sesión se autoriza contra la membresía actual y la propiedad de la
sesión.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.modules.workspaces.events import (
    EVENT_MESSAGE_CREATED,
    MESSAGE_EVENTS,
    WORKSPACE_EVENTS_CHANNEL,
    room_for,
    session_room_for,
)
from src.modules.workspaces.message.schemas import MessageCreate, MessageRead
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.membership.services import MembershipService
from src.modules.workspaces.session.schemas import ChatSessionRead
from src.modules.workspaces.session.services import SessionService

WORKSPACE_ID = 7
SENDER_USER = 1
RECIPIENT_USER = 2
SENDER_SESSION = 100
RECIPIENT_SESSION = 200


def sender_session() -> ChatSessionRead:
    return ChatSessionRead(
        id=SENDER_SESSION,
        workspace_id=WORKSPACE_ID,
        owner_user_id=SENDER_USER,
        actor_profile_id=10,
        kind="user",
        status="active",
    )


def build_message_service() -> MessageService:
    service = MessageService()
    service.MessageRepository = AsyncMock()
    service.SessionRepository = AsyncMock()
    service.MembershipRepository = AsyncMock()
    service.OperationRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.SessionService = AsyncMock()
    service.OperationService = AsyncMock()
    service.CommandLogService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )
    service.AuthorizationService.require_actor_ownership = AsyncMock(
        side_effect=lambda actor_profile_id, user_id, workspace_id, db=None: (
            AsyncMock(id=actor_profile_id, user_id=user_id),
            None,
        )
    )
    service.MembershipRepository.get_membership = AsyncMock(
        return_value=(AsyncMock(status="active"), None)
    )
    service.SessionService.require_participant_session = AsyncMock(
        return_value=(sender_session(), None)
    )
    service.SessionRepository.get_session = AsyncMock(
        return_value=ChatSessionRead(
            id=RECIPIENT_SESSION,
            workspace_id=WORKSPACE_ID,
            owner_user_id=RECIPIENT_USER,
            actor_profile_id=20,
            kind="user",
            status="active",
        )
    )
    service.MessageRepository.create_message = AsyncMock(
        return_value=MessageRead(
            id=500,
            workspace_id=WORKSPACE_ID,
            session_id=SENDER_SESSION,
            sender_user_id=SENDER_USER,
            sender_actor_id=10,
            recipient_session_id=RECIPIENT_SESSION,
            recipient_actor_id=20,
            correlation_id=None,
            operation_id=None,
            body="hola",
            kind="request",
            status="persisted",
        )
    )
    return service


def message_payload(
    session_id: int | None = SENDER_SESSION,
    recipient_session_id: int | None = RECIPIENT_SESSION,
) -> dict:
    data = {
        "workspace_id": WORKSPACE_ID,
        "message": {"id": 500, "body": "hola"},
    }
    if session_id is not None:
        data["session_id"] = session_id
    if recipient_session_id is not None:
        data["recipient_session_id"] = recipient_session_id
    return data


def build_socket():
    from src.sockets.workspaces.socket import WorkspacesEvents

    socket = WorkspacesEvents.__new__(WorkspacesEvents)
    socket.sio = AsyncMock()
    socket.namespace = "/workspaces"
    socket.emit_room = AsyncMock()
    socket.enter_room = AsyncMock()
    return socket


class TestRoomNaming:
    def test_the_workspace_room_is_scoped_to_the_workspace(self):
        assert room_for(7) == "workspace:7"

    def test_a_session_room_is_scoped_to_the_session(self):
        assert session_room_for(100) == "session:100"

    def test_message_events_never_use_the_workspace_room(self):
        assert EVENT_MESSAGE_CREATED in MESSAGE_EVENTS


class TestPublishedEvents:
    @pytest.mark.asyncio
    async def test_message_created_carries_both_sessions_and_the_message(self):
        service = build_message_service()

        with patch(
            "src.modules.workspaces.message.services.publish_workspace_event"
        ) as publish:
            await service.send_message(
                WORKSPACE_ID,
                SENDER_USER,
                MessageCreate(
                    session_id=SENDER_SESSION,
                    recipient_session_id=RECIPIENT_SESSION,
                    text="hola",
                ),
                db=AsyncMock(),
            )

        publish.assert_called_once()
        event, workspace_id, payload = publish.call_args.args
        assert event == EVENT_MESSAGE_CREATED
        assert workspace_id == WORKSPACE_ID
        assert payload["message"]["id"] == 500
        assert payload["workspace_id"] == WORKSPACE_ID
        assert payload["session_id"] == SENDER_SESSION
        assert payload["recipient_session_id"] == RECIPIENT_SESSION

    def test_the_channel_is_shared_by_every_workspace_event(self):
        assert WORKSPACE_EVENTS_CHANNEL == "workspace:events"


class TestSessionTargetedDelivery:
    @pytest.mark.asyncio
    async def test_a_message_reaches_only_the_two_participating_sessions(self):
        socket = build_socket()

        await socket.publish(
            {
                "event": EVENT_MESSAGE_CREATED,
                "workspace_id": WORKSPACE_ID,
                "data": message_payload(),
            }
        )

        rooms = [call.args[0] for call in socket.emit_room.await_args_list]
        assert set(rooms) == {
            session_room_for(SENDER_SESSION),
            session_room_for(RECIPIENT_SESSION),
        }
        assert room_for(WORKSPACE_ID) not in rooms
        events = {call.args[1] for call in socket.emit_room.await_args_list}
        assert events == {EVENT_MESSAGE_CREATED}

    @pytest.mark.asyncio
    async def test_a_message_without_a_recipient_session_is_not_broadcast(self):
        socket = build_socket()

        await socket.publish(
            {
                "event": EVENT_MESSAGE_CREATED,
                "workspace_id": WORKSPACE_ID,
                "data": message_payload(recipient_session_id=None),
            }
        )

        socket.emit_room.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_message_without_a_sender_session_is_not_broadcast(self):
        socket = build_socket()

        await socket.publish(
            {
                "event": EVENT_MESSAGE_CREATED,
                "workspace_id": WORKSPACE_ID,
                "data": message_payload(session_id=None),
            }
        )

        socket.emit_room.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_other_workspace_events_still_reach_the_workspace_room(self):
        socket = build_socket()

        await socket.publish(
            {
                "event": "operation.updated",
                "workspace_id": WORKSPACE_ID,
                "data": {"operation_id": 9},
            }
        )

        socket.emit_room.assert_awaited_once_with(
            room_for(WORKSPACE_ID), "operation.updated", {"operation_id": 9}
        )


class TestSessionSubscription:
    def resolve_services(self, membership, sessions):
        def resolve_service(cls):
            return {
                MembershipService: membership,
                SessionService: sessions,
            }[cls]

        return resolve_service

    @pytest.mark.asyncio
    async def test_subscribing_to_an_owned_session_enters_its_room(self):
        socket = build_socket()
        membership = AsyncMock()
        membership.get_membership_state = AsyncMock(
            return_value=(
                AsyncMock(
                    user_id=SENDER_USER,
                    capabilities=["read"],
                    actor_profile_required=False,
                ),
                None,
            )
        )
        sessions = AsyncMock()
        sessions.require_participant_session = AsyncMock(
            return_value=(sender_session(), None)
        )

        with patch(
            "src.sockets.workspaces.socket.resolve",
            side_effect=self.resolve_services(membership, sessions),
        ), patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.subscribe_session(
                "sid-1",
                {"workspace_id": WORKSPACE_ID, "session_id": SENDER_SESSION},
            )

        assert result is True
        socket.enter_room.assert_awaited_once_with(
            "sid-1", session_room_for(SENDER_SESSION)
        )
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "session.subscribed"
        assert emitted["data"]["session_id"] == SENDER_SESSION

    @pytest.mark.asyncio
    async def test_subscribing_to_a_foreign_session_is_denied(self):
        from src.modules.workspaces.exceptions import CapabilityDeniedError

        socket = build_socket()
        membership = AsyncMock()
        membership.get_membership_state = AsyncMock(
            return_value=(AsyncMock(actor_profile_required=False), None)
        )
        sessions = AsyncMock()
        sessions.require_participant_session = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        with patch(
            "src.sockets.workspaces.socket.resolve",
            side_effect=self.resolve_services(membership, sessions),
        ), patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.subscribe_session(
                "sid-1",
                {"workspace_id": WORKSPACE_ID, "session_id": 999},
            )

        assert result is None
        socket.enter_room.assert_not_awaited()
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "socket_error"
        assert emitted["data"]["code"] == "forbidden"

    @pytest.mark.asyncio
    async def test_a_member_without_actor_cannot_subscribe_to_a_session(self):
        socket = build_socket()
        membership = AsyncMock()
        membership.get_membership_state = AsyncMock(
            return_value=(AsyncMock(actor_profile_required=True), None)
        )
        sessions = AsyncMock()

        with patch(
            "src.sockets.workspaces.socket.resolve",
            side_effect=self.resolve_services(membership, sessions),
        ), patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.subscribe_session(
                "sid-1",
                {"workspace_id": WORKSPACE_ID, "session_id": SENDER_SESSION},
            )

        assert result is None
        socket.enter_room.assert_not_awaited()
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "socket_error"
        assert emitted["data"]["code"] == "actor_profile_required"

    @pytest.mark.asyncio
    async def test_a_subscription_without_session_id_is_rejected(self):
        socket = build_socket()

        with patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.subscribe_session(
                "sid-1", {"workspace_id": WORKSPACE_ID}
            )

        assert result is None
        socket.enter_room.assert_not_awaited()
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "socket_error"
        assert emitted["data"]["code"] == "invalid_request"


class TestRoomAuthorization:
    @pytest.mark.asyncio
    async def test_joining_without_membership_is_denied(self):
        from src.sockets.workspaces.socket import WorkspacesEvents

        socket = WorkspacesEvents.__new__(WorkspacesEvents)
        socket.sio = AsyncMock()
        socket.namespace = "/workspaces"

        membership_service = AsyncMock()
        membership_service.get_membership_state = AsyncMock(
            return_value=(None, Exception("denied"))
        )

        with patch(
            "src.sockets.workspaces.socket.resolve", return_value=membership_service
        ), patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.join_workspace(
                "sid-1", {"workspace_id": WORKSPACE_ID}
            )

        assert result is None
        socket.sio.emit.assert_awaited()
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "socket_error"
        assert emitted["data"]["code"] == "forbidden"

    @pytest.mark.asyncio
    async def test_joining_with_membership_enters_the_room(self):
        from src.sockets.workspaces.socket import WorkspacesEvents

        socket = WorkspacesEvents.__new__(WorkspacesEvents)
        socket.sio = AsyncMock()
        socket.namespace = "/workspaces"
        socket.enter_room = AsyncMock()

        membership_service = AsyncMock()
        membership_service.get_membership_state = AsyncMock(
            return_value=(
                AsyncMock(
                    user_id=SENDER_USER,
                    capabilities=["read"],
                    actor_profile_required=False,
                ),
                None,
            )
        )

        with patch(
            "src.sockets.workspaces.socket.resolve", return_value=membership_service
        ), patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.join_workspace(
                "sid-1", {"workspace_id": WORKSPACE_ID}
            )

        assert result is True
        socket.enter_room.assert_awaited_once_with("sid-1", room_for(WORKSPACE_ID))
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "workspace.joined"
        assert emitted["data"]["workspace_id"] == WORKSPACE_ID

    @pytest.mark.asyncio
    async def test_member_without_actor_cannot_subscribe_to_workspace_room(self):
        from src.sockets.workspaces.socket import WorkspacesEvents

        socket = WorkspacesEvents.__new__(WorkspacesEvents)
        socket.sio = AsyncMock()
        socket.namespace = "/workspaces"
        socket.enter_room = AsyncMock()
        membership_service = AsyncMock()
        membership_service.get_membership_state.return_value = (
            AsyncMock(actor_profile_required=True),
            None,
        )

        with patch(
            "src.sockets.workspaces.socket.resolve", return_value=membership_service
        ), patch(
            "src.sockets.workspaces.socket.get_session",
            return_value={"id": SENDER_USER, "role": 1},
        ):
            result = await socket.join_workspace("sid-1", {"workspace_id": WORKSPACE_ID})

        assert result is None
        socket.enter_room.assert_not_awaited()
        emitted = socket.sio.emit.await_args.kwargs
        assert emitted["event"] == "socket_error"
        assert emitted["data"]["code"] == "actor_profile_required"
