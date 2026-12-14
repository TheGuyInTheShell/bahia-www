"""Unit tests for the Workspaces MCP controller and tool contracts."""

import asyncio
import importlib
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from core.lib.decorators.exceptions import BaseError
from core.security.shield.shield import Shield
from src.modules.workspaces.actor.schemas import ActorProfileRead
from src.modules.workspaces.message.schemas import MessagePage, MessageRead
from src.modules.workspaces.session.schemas import ChatSessionRead, RecipientSessionRead
from src.modules.workspaces.workspace.schemas import WorkspaceListItem

mcp_registry = importlib.import_module("core.lib.register.auto_router_mcp")

EXPECTED_TOOLS = {
    "workspace_list",
    "actor_list",
    "actor_create",
    "actor_update",
    "workspace_session_list",
    "workspace_session_open",
    "workspace_recipients",
    "workspace_messages",
    "workspace_message_send",
}


class _FakeSession:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *_):
        return None


class _SampleDomainError(BaseError):
    message = "Action not permitted."
    code = "CAPABILITY_DENIED"
    status_code = 403


def test_workspaces_mcp_exposes_expected_tools_and_distinct_shield_capabilities() -> None:
    from src.mcp.workspaces.controller import WorkspacesMCP

    definitions = mcp_registry._extract_tool_definitions(WorkspacesMCP)
    assert {tool.name for tool in definitions} == EXPECTED_TOOLS

    seen_permissions: set[str] = set()
    for tool in definitions:
        handler = getattr(WorkspacesMCP, tool.handler_name)
        permissions = getattr(handler, "__shield_permissions__", None)
        assert permissions, f"Tool {tool.name} must declare @Shield.need"
        for perm in permissions:
            assert perm["type"] == "mcp"
            assert perm["name"] not in seen_permissions, (
                f"Duplicate Shield permission name {perm['name']}"
            )
            seen_permissions.add(perm["name"])


def test_workspaces_mcp_does_not_accept_client_identity_arguments() -> None:
    import inspect

    from src.mcp.workspaces.controller import WorkspacesMCP

    forbidden_params = {"user_id", "sender_user_id", "owner_user_id", "role", "role_id"}
    for tool in mcp_registry._extract_tool_definitions(WorkspacesMCP):
        sig = inspect.signature(getattr(WorkspacesMCP, tool.handler_name))
        assert not (forbidden_params & set(sig.parameters)), (
            f"Tool {tool.name} must not accept client identity parameters"
        )


def test_workspaces_mcp_requires_authenticated_mcp_user_id() -> None:
    from src.mcp.workspaces.controller import WorkspacesMCP

    controller = object.__new__(WorkspacesMCP)
    request = SimpleNamespace(state=SimpleNamespace())
    with patch(
        "src.mcp.workspaces.controller.get_http_request",
        return_value=request,
    ):
        with pytest.raises(HTTPException) as exc:
            controller._current_user_id()
    assert exc.value.status_code == 401


def test_workspaces_mcp_delegates_to_services_with_authenticated_user_id() -> None:
    from src.mcp.workspaces.controller import WorkspacesMCP

    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    workspace_item = WorkspaceListItem(
        id=7,
        uid="ws-alpha",
        slug="alpha",
        title="Alpha",
        description="Desc",
        visibility="private",
        access_mode="read",
        owner_user_id=42,
        status="active",
    )
    actor = ActorProfileRead(
        id=11,
        workspace_id=7,
        user_id=42,
        title="OpenCode Dev",
        knowledge_description="Backend context",
        entry_requirements="",
        created_at=now,
        updated_at=now,
    )
    session = ChatSessionRead(
        id=101,
        workspace_id=7,
        owner_user_id=42,
        actor_profile_id=11,
        kind="user",
        status="active",
        created_at=now,
    )
    recipient = RecipientSessionRead(
        session_id=202,
        actor_id=22,
        actor_title="Gemini Reviewer",
        knowledge_description="Reviews UI",
        user_id=99,
        created_at=now,
    )
    message = MessageRead(
        id=301,
        workspace_id=7,
        session_id=101,
        sender_user_id=42,
        sender_actor_id=11,
        recipient_session_id=202,
        recipient_actor_id=22,
        correlation_id="corr-1",
        body="Hola Gemini",
        language="es",
        kind="request",
        status="persisted",
        created_at=now,
    )

    controller = object.__new__(WorkspacesMCP)
    workspace_service = SimpleNamespace(
        list_workspaces=AsyncMock(return_value=([workspace_item], None))
    )
    actor_service = SimpleNamespace(
        list_own_actors=AsyncMock(return_value=([actor], None)),
        create_actor_profile=AsyncMock(return_value=(actor, None)),
        update_actor_profile=AsyncMock(return_value=(actor, None)),
    )
    session_service = SimpleNamespace(
        list_sessions=AsyncMock(return_value=([session], None)),
        create_session=AsyncMock(return_value=(session, None)),
        list_recipient_sessions=AsyncMock(return_value=([recipient], None)),
    )
    message_service = SimpleNamespace(
        list_messages=AsyncMock(
            return_value=(MessagePage(items=[message], next_cursor="cur-2"), None)
        ),
        send_message=AsyncMock(return_value=(message, None)),
    )
    request = SimpleNamespace(state=SimpleNamespace(mcp_user_id=42))

    with (
        patch("src.mcp.workspaces.controller.SessionAsync", _FakeSession),
        patch("src.mcp.workspaces.controller.get_http_request", return_value=request),
        patch.multiple(
            controller,
            WorkspaceService=workspace_service,
            ActorService=actor_service,
            SessionService=session_service,
            MessageService=message_service,
            create=True,
        ),
    ):
        ws_res = asyncio.run(controller.workspace_list())
        actors_res = asyncio.run(controller.actor_list(workspace_id=7))
        created_actor = asyncio.run(
            controller.actor_create(
                workspace_id=7,
                title="OpenCode Dev",
                knowledge_description="Backend context",
            )
        )
        updated_actor = asyncio.run(
            controller.actor_update(
                workspace_id=7,
                actor_id=11,
                title="OpenCode Senior",
            )
        )
        sessions_res = asyncio.run(controller.workspace_session_list(workspace_id=7))
        opened_session = asyncio.run(
            controller.workspace_session_open(workspace_id=7, actor_id=11)
        )
        recipients_res = asyncio.run(controller.workspace_recipients(workspace_id=7))
        messages_res = asyncio.run(
            controller.workspace_messages(workspace_id=7, session_id=101, after=None, limit=25)
        )
        sent_res = asyncio.run(
            controller.workspace_message_send(
                workspace_id=7,
                session_id=101,
                recipient_session_id=202,
                text="Hola Gemini",
                idempotency_key="idem-1",
                correlation_id=None,
                language="es",
            )
        )

    assert ws_res["status"] == "ok" and ws_res["workspaces"][0]["id"] == 7
    assert actors_res["status"] == "ok" and actors_res["actors"][0]["id"] == 11
    assert created_actor["status"] == "ok" and created_actor["actor"]["id"] == 11
    assert updated_actor["status"] == "ok" and updated_actor["actor"]["id"] == 11
    assert sessions_res["status"] == "ok" and sessions_res["sessions"][0]["id"] == 101
    assert opened_session["status"] == "ok" and opened_session["session"]["id"] == 101
    assert recipients_res["status"] == "ok" and recipients_res["recipients"][0]["session_id"] == 202
    assert messages_res["status"] == "ok" and messages_res["next_cursor"] == "cur-2"
    assert sent_res["status"] == "ok" and sent_res["message"]["id"] == 301

    workspace_service.list_workspaces.assert_awaited_once()
    assert workspace_service.list_workspaces.call_args.args[0] == 42
    actor_service.list_own_actors.assert_awaited_once()
    assert actor_service.list_own_actors.call_args.args[:2] == (7, 42)
    session_service.create_session.assert_awaited_once()
    assert session_service.create_session.call_args.args[:2] == (7, 42)
    message_service.send_message.assert_awaited_once()
    assert message_service.send_message.call_args.kwargs["idempotency_key"] == "idem-1"


def test_workspaces_mcp_serializes_domain_errors_consistently() -> None:
    from src.mcp.workspaces.controller import WorkspacesMCP

    controller = object.__new__(WorkspacesMCP)
    actor_service = SimpleNamespace(
        list_own_actors=AsyncMock(return_value=(None, _SampleDomainError()))
    )
    request = SimpleNamespace(state=SimpleNamespace(mcp_user_id=42))

    with (
        patch("src.mcp.workspaces.controller.SessionAsync", _FakeSession),
        patch("src.mcp.workspaces.controller.get_http_request", return_value=request),
        patch.multiple(controller, ActorService=actor_service, create=True),
    ):
        err_res = asyncio.run(controller.actor_list(workspace_id=7))
        empty_update = asyncio.run(controller.actor_update(workspace_id=7, actor_id=11))

    assert err_res == {
        "status": "error",
        "code": "CAPABILITY_DENIED",
        "message": "Action not permitted.",
        "status_code": 403,
    }
    assert empty_update["status"] == "error"
    assert empty_update["code"] == "VALIDATION_FAILED"
    assert empty_update["status_code"] == 422


def test_workspaces_mcp_registers_with_mcp_shield_context() -> None:
    from src.mcp.workspaces.controller import WorkspacesMCP

    assert getattr(WorkspacesMCP, "__shield_context_marker__", False) is True
    assert Shield is not None
