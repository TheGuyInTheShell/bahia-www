"""Integration tests for real HTTP <-> MCP Workspace messaging and auth."""

from __future__ import annotations

import asyncio
import importlib
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastmcp.server.auth.providers.jwt import JWTVerifier
from sqlalchemy import Table, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.config.settings import settings
from core.database import get_async_db
from core.security.shield.provider import ResolverProvider
from core.security.shield.shield import Shield
from main import app as main_app
from src.modules.auth.client_sessions.models import ClientSession
from src.modules.auth.shields import AuthShieldMCP
from src.modules.options.models import Options
from src.modules.roles.models import Role
from src.modules.users.models import User
from src.modules.workspaces.actor.models import ActorProfile
from src.modules.workspaces.events import EVENT_MESSAGE_CREATED
from src.modules.workspaces.membership.models import WorkspaceMembership
from src.modules.workspaces.message.constants import MESSAGE_REQUEST, MESSAGE_RESPONSE
from src.modules.workspaces.message.models import Message
from src.modules.workspaces.operation.models import Operation
from src.modules.workspaces.session.models import ChatSession
from src.modules.workspaces.workspace.models import Workspace

mcp_registry = importlib.import_module("core.lib.register.auto_router_mcp")

JWT_SECRET = settings.JWT_KEY
JWT_ALG = settings.JWT_ALG
USER_A = 101  # OpenCode
USER_B = 102  # Gemini
USER_C = 103  # Third member (observer)


class _AllowWorkspacesApiShield(ResolverProvider):
    """HTTP routes still call UsersService.get_current_user_id on the JWT."""

    def resolve(self, *args: Any, **kwargs: Any) -> bool:
        return True


def _make_token(
    *,
    user_id: int,
    sid: str,
    token_type: str = "access",
    role: int = 1,
    client_id: str | None = None,
    scope: str | None = None,
) -> str:
    payload: dict[str, Any] = {
        "id": user_id,
        "sub": str(user_id),
        "role": role,
        "type": token_type,
        "sid": sid,
        "exp": int(time.time()) + 300,
    }
    if client_id:
        payload["client_id"] = client_id
    if scope:
        payload["scope"] = scope
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def _mcp_call(
    client: TestClient,
    headers: dict[str, str],
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int = 1,
) -> tuple[Any, dict[str, str]]:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    response = client.post("/mcp/", json=body, headers=headers)
    return response, dict(response.headers)


def _parse_mcp_result(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    if response.headers["content-type"].startswith("text/event-stream"):
        payload = json.loads(
            next(
                line[5:]
                for line in response.text.splitlines()
                if line.startswith("data:")
            )
        )
    else:
        payload = response.json()
    assert "error" not in payload, payload
    return payload["result"]


def _tool_data(response: Any) -> dict[str, Any]:
    result = _parse_mcp_result(response)
    assert not result.get("isError"), result
    if "structuredContent" in result:
        sc = result["structuredContent"]
        if isinstance(sc, dict) and "status" not in sc and isinstance(sc.get("result"), dict):
            return sc["result"]
        return sc
    text = result["content"][0]["text"]
    return json.loads(text)


def _init_mcp(client: TestClient, token: str) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}",
    }
    res, res_headers = _mcp_call(
        client,
        headers,
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "opencode-test", "version": "1.0"},
        },
        req_id=1,
    )
    initialized = _parse_mcp_result(res)
    assert initialized["serverInfo"]["name"] == "BahiaMCP"
    session_headers = {
        **headers,
        "MCP-Session-Id": res_headers["mcp-session-id"],
        "MCP-Protocol-Version": initialized["protocolVersion"],
    }
    notified = client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=session_headers,
    )
    assert notified.status_code == 202
    return session_headers


@pytest.fixture(scope="module")
def app_harness():
    """Module-scoped FastAPI app (HTTP Workspaces API + Streamable HTTP MCP)."""
    state: dict[str, Any] = {
        "factory": None,
        "active_sids": {"sid-a", "sid-b", "sid-c"},
        "published_events": [],
    }

    class _SessionFactory:
        def __init__(self) -> None:
            self._cm = None

        async def __aenter__(self):
            self._cm = state["factory"]()
            return await self._cm.__aenter__()

        async def __aexit__(self, exc_type, exc, tb):
            assert self._cm is not None
            return await self._cm.__aexit__(exc_type, exc, tb)

    async def _override_db():
        async with state["factory"]() as session:
            yield session

    class _FakeAuthService:
        def decode_token(self, token: str):
            try:
                data = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
                return SimpleNamespace(**data), None
            except Exception as exc:
                return None, str(exc)

        async def get_user_by_id(self, user_id: int):
            if user_id in (USER_A, USER_B, USER_C):
                return SimpleNamespace(id=user_id, role=1), None
            return None, "not found"

    class _FakeClientSessionService:
        async def is_active(self, sid: str | None) -> bool:
            return sid in state["active_sids"]

    async def _fake_get_current_user_id(request, db=None):
        auth_header = request.headers.get("Authorization", "")
        token = auth_header.split(" ", 1)[1] if auth_header.startswith("Bearer ") else ""
        data = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        return int(data["id"]), None

    orig_db_override = main_app.dependency_overrides.get(get_async_db)
    main_app.dependency_overrides[get_async_db] = _override_db

    mcp_shield = AuthShieldMCP()
    mcp_shield.AuthService = cast(Any, _FakeAuthService())
    mcp_shield.ClientSessionService = cast(Any, _FakeClientSessionService())

    orig_mcp_resolver = Shield._resolvers.get("MCP")
    orig_ws_resolver = Shield._resolvers.get("Workspaces API")
    Shield._resolvers["MCP"] = mcp_shield
    Shield._resolvers["Workspaces API"] = _AllowWorkspacesApiShield()

    async def _fake_get_user_by_id(user_id: int, db=None):
        if user_id in (USER_A, USER_B, USER_C):
            return SimpleNamespace(id=user_id, role=1), None
        return None, "User not found"

    with (
        patch("src.mcp.workspaces.controller.SessionAsync", _SessionFactory),
        patch(
            "src.modules.auth.services.AuthService.get_user_by_id",
            side_effect=_fake_get_user_by_id,
        ),
        patch(
            "src.modules.users.services.UsersService.get_current_user_id",
            side_effect=_fake_get_current_user_id,
        ),
        patch(
            "src.modules.workspaces.message.services.publish_workspace_event",
            side_effect=lambda ev, wid, payload: state["published_events"].append(
                (ev, wid, payload)
            ),
        ),
        patch(
            "src.modules.workspaces.command.services.CommandLogService.record_ingress",
            return_value=(None, None),
        ),
        patch.object(settings, "MODE", "DEVELOPMENT"),
    ):
        with TestClient(main_app, client=("127.0.0.1", 50002)) as client:
            yield client, state

    if orig_db_override is not None:
        main_app.dependency_overrides[get_async_db] = orig_db_override
    else:
        main_app.dependency_overrides.pop(get_async_db, None)
    if orig_mcp_resolver:
        Shield._resolvers["MCP"] = orig_mcp_resolver
    if orig_ws_resolver:
        Shield._resolvers["Workspaces API"] = orig_ws_resolver


@pytest.fixture
def env(app_harness):
    """Per-test isolated SQLite in-memory database."""
    client, state = app_harness

    async def _setup():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            for model in (
                Options,
                Role,
                User,
                ClientSession,
                Workspace,
                WorkspaceMembership,
                ActorProfile,
                ChatSession,
                Message,
                Operation,
            ):
                await conn.run_sync(cast(Table, model.__table__).create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as seed:
            now = datetime.now(timezone.utc)
            role = Role(name="member", description="Member", level=10, disabled=False)
            role.id = 1
            await role.save(seed)
            for uid, sid in ((USER_A, "sid-a"), (USER_B, "sid-b"), (USER_C, "sid-c")):
                u = User(
                    username=f"user_{uid}",
                    email=f"user{uid}@test.local",
                    full_name=f"User {uid}",
                    password="x",
                    role_ref=1,
                )
                u.id = uid
                await u.save(seed)
                await ClientSession(
                    sid=sid,
                    client_id="opencode-test",
                    user_id=uid,
                    refresh_hash=f"hash-{sid}",
                    expires_at=now + timedelta(hours=1),
                ).save(seed)
            ws = Workspace(
                slug="team-ws",
                title="Team Workspace",
                owner_user_id=USER_A,
                visibility="private",
                access_mode="read",
            )
            await ws.save(seed)
            for uid, caps in (
                (USER_A, ["read", "owner"]),
                (USER_B, ["read"]),
                (USER_C, ["read"]),
            ):
                await WorkspaceMembership(
                    workspace_id=ws.id,
                    user_id=uid,
                    capabilities=caps,
                    status="active",
                ).save(seed)
            await seed.commit()
            ws_id = ws.id
        return engine, factory, ws_id

    engine, factory, ws_id = asyncio.run(_setup())
    state["factory"] = factory
    state["active_sids"] = {"sid-a", "sid-b", "sid-c"}
    state["published_events"] = []

    yield {
        "client": client,
        "workspace_id": ws_id,
        "active_sids": state["active_sids"],
        "published_events": state["published_events"],
        "factory": factory,
    }

    asyncio.run(engine.dispose())


def test_mcp_auth_enforces_jwt_refresh_revocation_and_membership_even_in_development(env) -> None:
    client: TestClient = env["client"]
    ws_id: int = env["workspace_id"]
    active_sids: set[str] = env["active_sids"]
    factory = env["factory"]

    # Missing JWT -> 401
    unauth = client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={"Accept": "application/json, text/event-stream"},
    )
    assert unauth.status_code == 401

    # Refresh token -> rejected at Shield (401/403 inside MCP tool call)
    refresh_token = _make_token(user_id=USER_A, sid="sid-a", token_type="refresh")
    refresh_headers = _init_mcp(client, refresh_token)
    res, _ = _mcp_call(
        client,
        refresh_headers,
        "tools/call",
        {"name": "workspace_list", "arguments": {}},
        req_id=2,
    )
    payload = res.json() if not res.headers["content-type"].startswith("text/event-stream") else json.loads(
        next(line[5:] for line in res.text.splitlines() if line.startswith("data:"))
    )
    assert "error" in payload or payload["result"].get("isError") is True

    # Valid access token -> succeeds
    access_token = _make_token(user_id=USER_A, sid="sid-a")
    mcp_headers = _init_mcp(client, access_token)
    res, _ = _mcp_call(
        client,
        mcp_headers,
        "tools/call",
        {"name": "workspace_list", "arguments": {}},
        req_id=3,
    )
    assert _tool_data(res)["status"] == "ok"

    # Revoke session -> subsequent call fails even in DEVELOPMENT mode
    async def _revoke_a():
        async with factory() as db:
            row = (
                await db.execute(
                    select(ClientSession).where(ClientSession.sid == "sid-a")
                )
            ).scalar_one()
            row.revoked_at = datetime.now(timezone.utc)
            await db.commit()

    asyncio.run(_revoke_a())
    res, _ = _mcp_call(
        client,
        mcp_headers,
        "tools/call",
        {"name": "workspace_list", "arguments": {}},
        req_id=4,
    )
    revoked_payload = res.json() if not res.headers["content-type"].startswith("text/event-stream") else json.loads(
        next(line[5:] for line in res.text.splitlines() if line.startswith("data:"))
    )
    assert "error" in revoked_payload or revoked_payload["result"].get("isError") is True

    # Remove User B's membership -> User B denied on workspace tools
    async def _deactivate_b():
        async with factory() as db:
            row = (
                await db.execute(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == ws_id,
                        WorkspaceMembership.user_id == USER_B,
                    )
                )
            ).scalar_one()
            row.is_deleted = True
            await db.commit()

    asyncio.run(_deactivate_b())
    b_headers = _init_mcp(client, _make_token(user_id=USER_B, sid="sid-b"))
    res, _ = _mcp_call(
        client,
        b_headers,
        "tools/call",
        {"name": "actor_list", "arguments": {"workspace_id": ws_id}},
        req_id=5,
    )
    assert _tool_data(res)["status"] == "error"
    assert _tool_data(res)["code"] == "CAPABILITY_DENIED"


def test_bidirectional_http_mcp_messaging_isolation_correlation_and_cursor(env) -> None:
    client: TestClient = env["client"]
    ws_id: int = env["workspace_id"]
    published_events: list[tuple[str, int, dict[str, Any]]] = env["published_events"]

    mcp_a = _init_mcp(client, _make_token(user_id=USER_A, sid="sid-a"))
    http_b = {"Authorization": f"Bearer {_make_token(user_id=USER_B, sid='sid-b')}"}
    mcp_c = _init_mcp(client, _make_token(user_id=USER_C, sid="sid-c"))

    # 1. OpenCode (User A) creates & updates its own Actor and opens a session via MCP
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "actor_create",
            "arguments": {
                "workspace_id": ws_id,
                "title": "OpenCode",
                "knowledge_description": "Backend engineer",
            },
        },
        req_id=10,
    )
    actor_a = _tool_data(res)["actor"]
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "actor_update",
            "arguments": {
                "workspace_id": ws_id,
                "actor_id": actor_a["id"],
                "title": "OpenCode Backend",
            },
        },
        req_id=11,
    )
    assert _tool_data(res)["actor"]["title"] == "OpenCode Backend"
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_session_open",
            "arguments": {"workspace_id": ws_id, "actor_id": actor_a["id"]},
        },
        req_id=12,
    )
    session_a = _tool_data(res)["session"]

    # 2. Gemini (User B) creates its Actor and session via HTTP API
    r_actor_b = client.post(
        f"/api/v1/workspaces/{ws_id}/actors",
        json={"title": "Gemini", "knowledge_description": "UI & product context"},
        headers=http_b,
    )
    assert r_actor_b.status_code == 200, r_actor_b.text
    actor_b = r_actor_b.json()
    r_sess_b = client.post(
        f"/api/v1/workspaces/{ws_id}/sessions",
        json={"actor_profile_id": actor_b["id"]},
        headers=http_b,
    )
    assert r_sess_b.status_code == 200, r_sess_b.text
    session_b = r_sess_b.json()

    # Third member User C also opens a session
    res, _ = _mcp_call(
        client,
        mcp_c,
        "tools/call",
        {
            "name": "actor_create",
            "arguments": {
                "workspace_id": ws_id,
                "title": "Observer",
                "knowledge_description": "Third party",
            },
        },
        req_id=13,
    )
    actor_c = _tool_data(res)["actor"]
    res, _ = _mcp_call(
        client,
        mcp_c,
        "tools/call",
        {
            "name": "workspace_session_open",
            "arguments": {"workspace_id": ws_id, "actor_id": actor_c["id"]},
        },
        req_id=14,
    )
    session_c = _tool_data(res)["session"]

    # 3. OpenCode discovers recipients via MCP (sees Gemini's title + knowledge_description)
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {"name": "workspace_recipients", "arguments": {"workspace_id": ws_id}},
        req_id=15,
    )
    recipients = _tool_data(res)["recipients"]
    assert any(
        r["session_id"] == session_b["id"]
        and r["actor_title"] == "Gemini"
        and r["knowledge_description"] == "UI & product context"
        for r in recipients
    )

    # 4. MCP -> HTTP: OpenCode sends request to Gemini
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": session_a["id"],
                "recipient_session_id": session_b["id"],
                "text": "What is the UI copy?",
                "idempotency_key": "mcp-req-1",
                "language": "en",
            },
        },
        req_id=16,
    )
    req_msg = _tool_data(res)["message"]
    assert req_msg["kind"] == MESSAGE_REQUEST
    corr_1 = req_msg["correlation_id"]
    assert corr_1

    # Private event published for A -> B only
    assert len(published_events) == 1
    assert published_events[0][0] == EVENT_MESSAGE_CREATED
    assert published_events[0][2]["session_id"] == session_a["id"]
    assert published_events[0][2]["recipient_session_id"] == session_b["id"]

    # Gemini reads via HTTP
    r_list_b = client.get(
        f"/api/v1/workspaces/{ws_id}/messages?session_id={session_b['id']}",
        headers=http_b,
    )
    assert r_list_b.status_code == 200
    assert r_list_b.json()["items"][0]["id"] == req_msg["id"]

    # User C cannot see A<->B messages via MCP
    res, _ = _mcp_call(
        client,
        mcp_c,
        "tools/call",
        {
            "name": "workspace_messages",
            "arguments": {"workspace_id": ws_id, "session_id": session_c["id"]},
        },
        req_id=17,
    )
    assert _tool_data(res)["items"] == []

    # Gemini replies via HTTP with correlation_id
    r_resp_b = client.post(
        f"/api/v1/workspaces/{ws_id}/messages",
        json={
            "session_id": session_b["id"],
            "recipient_session_id": session_a["id"],
            "text": "Use concise labels.",
            "correlation_id": corr_1,
        },
        headers={**http_b, "Idempotency-Key": "http-resp-1"},
    )
    assert r_resp_b.status_code == 200, r_resp_b.text
    resp_msg = r_resp_b.json()
    assert resp_msg["kind"] == MESSAGE_RESPONSE
    assert resp_msg["correlation_id"] == corr_1

    # OpenCode reads response via MCP
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_messages",
            "arguments": {"workspace_id": ws_id, "session_id": session_a["id"]},
        },
        req_id=18,
    )
    items = _tool_data(res)["items"]
    assert [m["id"] for m in items] == [req_msg["id"], resp_msg["id"]]

    # 5. HTTP -> MCP: Gemini initiates, OpenCode replies via MCP
    r_req_b = client.post(
        f"/api/v1/workspaces/{ws_id}/messages",
        json={
            "session_id": session_b["id"],
            "recipient_session_id": session_a["id"],
            "text": "Ready for review?",
        },
        headers={**http_b, "Idempotency-Key": "http-req-2"},
    )
    assert r_req_b.status_code == 200
    corr_2 = r_req_b.json()["correlation_id"]

    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": session_a["id"],
                "recipient_session_id": session_b["id"],
                "text": "Approved.",
                "idempotency_key": "mcp-resp-2",
                "correlation_id": corr_2,
            },
        },
        req_id=19,
    )
    mcp_resp = _tool_data(res)["message"]
    assert mcp_resp["kind"] == MESSAGE_RESPONSE
    assert mcp_resp["correlation_id"] == corr_2

    # 6. Cursor pagination across >1 page without duplicates
    res_p1, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_messages",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": session_a["id"],
                "limit": 2,
            },
        },
        req_id=20,
    )
    p1 = _tool_data(res_p1)
    assert len(p1["items"]) == 2
    assert p1["next_cursor"] is not None

    res_p2, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_messages",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": session_a["id"],
                "after": p1["next_cursor"],
                "limit": 2,
            },
        },
        req_id=21,
    )
    p2 = _tool_data(res_p2)
    assert len(p2["items"]) == 2
    all_ids = [m["id"] for m in p1["items"] + p2["items"]]
    assert len(set(all_ids)) == 4


def test_idempotency_correlation_fingerprint_limits_and_invalid_correlation(env) -> None:
    client: TestClient = env["client"]
    ws_id: int = env["workspace_id"]
    factory = env["factory"]

    mcp_a = _init_mcp(client, _make_token(user_id=USER_A, sid="sid-a"))
    http_b = {"Authorization": f"Bearer {_make_token(user_id=USER_B, sid='sid-b')}"}

    # Setup actors and sessions
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "actor_create",
            "arguments": {
                "workspace_id": ws_id,
                "title": "A",
                "knowledge_description": "A desc",
            },
        },
        req_id=30,
    )
    actor_a = _tool_data(res)["actor"]
    res, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_session_open",
            "arguments": {"workspace_id": ws_id, "actor_id": actor_a["id"]},
        },
        req_id=31,
    )
    sess_a = _tool_data(res)["session"]

    actor_b = client.post(
        f"/api/v1/workspaces/{ws_id}/actors",
        json={"title": "B", "knowledge_description": "B desc"},
        headers=http_b,
    ).json()
    sess_b = client.post(
        f"/api/v1/workspaces/{ws_id}/sessions",
        json={"actor_profile_id": actor_b["id"]},
        headers=http_b,
    ).json()

    # Open a request from B -> A so A has a valid correlation_id to reply to
    req_b = client.post(
        f"/api/v1/workspaces/{ws_id}/messages",
        json={
            "session_id": sess_b["id"],
            "recipient_session_id": sess_a["id"],
            "text": "Ping",
        },
        headers={**http_b, "Idempotency-Key": "b-ping-1"},
    ).json()
    corr_id = req_b["correlation_id"]

    # Send A -> B with correlation_id=None and idempotency_key="k-shared"
    res1, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": sess_a["id"],
                "recipient_session_id": sess_b["id"],
                "text": "Same text",
                "idempotency_key": "k-shared",
            },
        },
        req_id=32,
    )
    first_msg = _tool_data(res1)["message"]

    # Exact retry returns same message
    res_replay, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": sess_a["id"],
                "recipient_session_id": sess_b["id"],
                "text": "Same text",
                "idempotency_key": "k-shared",
            },
        },
        req_id=33,
    )
    assert _tool_data(res_replay)["message"]["id"] == first_msg["id"]

    # Same key + SAME text + DIFFERENT correlation_id -> MUST conflict (409)
    res_conflict, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": sess_a["id"],
                "recipient_session_id": sess_b["id"],
                "text": "Same text",
                "idempotency_key": "k-shared",
                "correlation_id": corr_id,
            },
        },
        req_id=34,
    )
    conflict_data = _tool_data(res_conflict)
    assert conflict_data["status"] == "error"
    assert conflict_data["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert conflict_data["status_code"] == 409

    # Invented correlation_id -> rejected
    res_bad_corr, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": sess_a["id"],
                "recipient_session_id": sess_b["id"],
                "text": "Bad corr",
                "idempotency_key": "k-bad-corr",
                "correlation_id": "non-existent-corr",
            },
        },
        req_id=35,
    )
    assert _tool_data(res_bad_corr)["status"] == "error"
    assert _tool_data(res_bad_corr)["code"] == "RECIPIENT_NOT_FOUND"

    # Message exceeding MESSAGE_MAX_CHARS -> rejected identically to HTTP
    oversized = "x" * (settings.MESSAGE_MAX_CHARS + 1)
    res_too_big, _ = _mcp_call(
        client,
        mcp_a,
        "tools/call",
        {
            "name": "workspace_message_send",
            "arguments": {
                "workspace_id": ws_id,
                "session_id": sess_a["id"],
                "recipient_session_id": sess_b["id"],
                "text": oversized,
                "idempotency_key": "k-too-big",
            },
        },
        req_id=36,
    )
    assert _tool_data(res_too_big)["status"] == "error"
    assert _tool_data(res_too_big)["code"] == "MESSAGE_TOO_LARGE"

    # Concurrent retry with same idempotency_key produces a single logical row
    async def _concurrent_send():
        from src.modules.workspaces.authorization.services import AuthorizationService
        from src.modules.workspaces.command.services import CommandLogService
        from src.modules.workspaces.membership.repository import MembershipRepository
        from src.modules.workspaces.message.repository import MessageRepository
        from src.modules.workspaces.message.schemas import MessageCreate
        from src.modules.workspaces.message.services import MessageService
        from src.modules.workspaces.operation.repository import OperationRepository
        from src.modules.workspaces.operation.services import OperationService
        from src.modules.workspaces.session.repository import SessionRepository
        from src.modules.workspaces.session.services import SessionService
        from src.modules.workspaces.actor.repository import ActorRepository

        def _build_msg_svc():
            mem_repo = MembershipRepository()
            act_repo = ActorRepository()
            sess_repo = SessionRepository()
            op_repo = OperationRepository()
            auth = AuthorizationService()
            auth.MembershipRepository = mem_repo
            auth.ActorRepository = act_repo
            sess_svc = SessionService()
            sess_svc.SessionRepository = sess_repo
            sess_svc.AuthorizationService = auth
            op_svc = OperationService()
            op_svc.OperationRepository = op_repo
            op_svc.AuthorizationService = auth
            cmd_svc = SimpleNamespace(record_ingress=lambda **kw: (None, None))
            svc = MessageService()
            svc.MessageRepository = MessageRepository()
            svc.SessionRepository = sess_repo
            svc.MembershipRepository = mem_repo
            svc.OperationRepository = op_repo
            svc.AuthorizationService = auth
            svc.SessionService = sess_svc
            svc.OperationService = op_svc
            svc.CommandLogService = cast(CommandLogService, cmd_svc)
            return svc

        async def _call_once():
            async with factory() as db:
                svc = _build_msg_svc()
                return await svc.send_message(
                    workspace_id=ws_id,
                    user_id=USER_A,
                    payload=MessageCreate(
                        session_id=sess_a["id"],
                        recipient_session_id=sess_b["id"],
                        text="Concurrent hello",
                    ),
                    idempotency_key="k-concurrent",
                    db=db,
                )

        return await asyncio.gather(_call_once(), _call_once())

    (r_c1, err_c1), (r_c2, err_c2) = asyncio.run(_concurrent_send())
    assert err_c1 is None and err_c2 is None
    assert r_c1 is not None and r_c2 is not None
    assert r_c1.id == r_c2.id

    # Verify only 3 messages exist in DB (b-ping-1 + k-shared + k-concurrent)
    async def _count():
        async with factory() as db:
            return (await db.execute(select(func.count(Message.id)))).scalar_one()

    assert asyncio.run(_count()) == 3
