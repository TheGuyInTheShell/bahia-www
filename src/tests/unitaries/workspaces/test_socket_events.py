"""Canal de notificación por Socket.IO.

Socket es un canal, no la fuente canónica: el mensaje se persiste antes de
emitir, y la sala se autoriza al entrar.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.modules.workspaces.events import (
    EVENT_MESSAGE_CREATED,
    WORKSPACE_EVENTS_CHANNEL,
    room_for,
)
from src.modules.workspaces.message.schemas import MessageCreate, MessageRead
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.membership.services import MembershipService
from src.modules.workspaces.session.schemas import ChatSessionRead

WORKSPACE_ID = 7
SENDER_USER = 1


def build_message_service() -> MessageService:
    service = MessageService()
    service.MessageRepository = AsyncMock()
    service.SessionRepository = AsyncMock()
    service.ActorRepository = AsyncMock()
    service.OperationRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.SessionService = AsyncMock()
    service.OperationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )
    service.SessionService.require_participant_session = AsyncMock(
        return_value=(
            ChatSessionRead(
                id=100,
                workspace_id=WORKSPACE_ID,
                owner_user_id=SENDER_USER,
                actor_profile_id=10,
                kind="user",
                status="active",
            ),
            None,
        )
    )
    service.ActorRepository.get_actor_profile_by_id = AsyncMock(
        return_value=AsyncMock(id=20, workspace_id=WORKSPACE_ID, user_id=2)
    )
    service.SessionRepository.list_sessions = AsyncMock(
        return_value=[
            ChatSessionRead(
                id=200,
                workspace_id=WORKSPACE_ID,
                owner_user_id=2,
                actor_profile_id=20,
                kind="user",
                status="active",
            )
        ]
    )
    service.MessageRepository.create_message = AsyncMock(
        return_value=MessageRead(
            id=500,
            workspace_id=WORKSPACE_ID,
            session_id=100,
            sender_user_id=SENDER_USER,
            sender_actor_id=10,
            recipient_session_id=200,
            recipient_actor_id=20,
            correlation_id=None,
            operation_id=None,
            body="hola",
            kind="request",
            status="persisted",
        )
    )
    return service


class TestRoomNaming:
    def test_room_is_scoped_to_the_workspace(self):
        assert room_for(7) == "workspace:7"


class TestPublishedEvents:
    @pytest.mark.asyncio
    async def test_message_created_carries_the_workspace_and_the_message(self):
        service = build_message_service()

        with patch(
            "src.modules.workspaces.message.services.publish_workspace_event"
        ) as publish:
            await service.send_message(
                WORKSPACE_ID,
                SENDER_USER,
                MessageCreate(recipient_actor_id=20, text="hola"),
                db=AsyncMock(),
            )

        publish.assert_called_once()
        event, workspace_id, payload = publish.call_args.args
        assert event == EVENT_MESSAGE_CREATED
        assert workspace_id == WORKSPACE_ID
        assert payload["message"]["id"] == 500
        assert payload["workspace_id"] == WORKSPACE_ID

    def test_the_channel_is_shared_by_every_workspace_event(self):
        assert WORKSPACE_EVENTS_CHANNEL == "workspace:events"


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
