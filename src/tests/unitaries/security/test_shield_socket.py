"""Tests del núcleo Shield Socket (spec 013) y del resolver de app."""

from typing import cast
from unittest.mock import AsyncMock

import pytest

from core.security.shield import Shield
from core.security.shield.errors import ShieldRegistryError
from core.security.shield.registry import PermissionNode, permission_registry
from core.security.shield.socket import (
    SocketContext,
    SocketResolverProvider,
    SocketSpec,
    access_token_from_socket,
    bind_session,
    cleanup_session,
    disconnect_session_sockets,
    get_session,
    make_undocumented_guard,
    session_sockets,
    set_socket_server,
    socket_sessions,
    unbind_session,
    wrap_socket_handler,
)


@pytest.fixture(autouse=True)
def _clean_sessions():
    socket_sessions.clear()
    session_sockets.clear()
    set_socket_server(None)
    yield
    socket_sessions.clear()
    session_sockets.clear()
    set_socket_server(None)
from src.modules.auth.shields import AuthSocketShield


NS = "/t"
SID = "sid-1"


def sio_mock():
    return AsyncMock()


def conn_spec() -> SocketSpec:
    return SocketSpec(
        name="s.conn", action="connection", type="socket",
        description="", context_holder=["TC"],
    )


def evt_spec() -> SocketSpec:
    return SocketSpec(
        name="s.subscribe", action="subscribe", type="socket",
        description="", context_holder=["TC"],
    )


class FakeResolver(SocketResolverProvider):
    def __init__(self, allowed: bool = True):
        self.allowed = allowed
        self.calls: list[SocketContext] = []

    async def resolve_socket(self, ctx: SocketContext) -> bool:
        self.calls.append(ctx)
        if self.allowed:
            ctx.claims = {"sub": "fake", "role": 1}
        return self.allowed


@pytest.fixture()
def token_factory():
    from src.modules.auth.services import AuthService

    auth = AuthService()

    def make(
        sub: str = "u1", role: int = 1, sid: str | None = "session-abc"
    ) -> str:
        data = {
            "sub": sub, "email": f"{sub}@x.com", "role": role,
            "full_name": "T", "id": 9,
        }
        if sid is not None:
            data["sid"] = sid
        tok, err = auth.create_token(data=data)
        assert err is None
        assert tok is not None
        return tok

    return make


# ---------------------------------------------------------------------------
# Decorador + registry
# ---------------------------------------------------------------------------


class TestShieldSocketDecorator:
    def test_tags_handler_and_registers_permission(self):
        @Shield.socket(name="s.evt", action="subscribe", type="socket",
                       description="d", context="CtxTest1")
        async def h(sid, data=None): ...

        cls = Shield.register(context="CtxTest1")(
            type("Cls", (), {"h": staticmethod(h)})
        )

        spec = cls.h.__shield_socket_specs__[0]
        assert spec.name == "s.evt" and spec.action == "subscribe"
        assert spec.context_holder[0] == "CtxTest1"
        node = permission_registry.get_node("CtxTest1")
        assert node is not None
        assert any(p.name == "s.evt" and p.type == "socket" for p in node.permissions)

    def test_explicit_context_is_not_overwritten_by_class_context(self):
        @Shield.socket(
            name="s.explicit",
            action="subscribe",
            type="socket",
            description="d",
            context="ExplicitCtx",
        )
        async def handler(sid):
            ...

        cls = Shield.register(context="ClassCtx")(
            type("Cls", (), {"handler": staticmethod(handler)})
        )

        spec = cls.handler.__shield_socket_specs__[0]
        assert spec.context_holder[0] == "ExplicitCtx"
        assert permission_registry.get_node("ExplicitCtx") is not None
        assert permission_registry.get_node("ClassCtx") is None

    def test_duplicate_raises(self):
        @Shield.socket(name="s.dup", action="x", type="socket",
                       description="", context="CtxDup")
        async def a(sid): ...

        Shield.register(context="CtxDup")(
            type("ClsA", (), {"a": staticmethod(a)})
        )

        with pytest.raises(ShieldRegistryError):

            @Shield.socket(name="s.dup", action="x", type="socket",
                           description="", context="CtxDup")
            async def b(sid): ...

            Shield.register(context="CtxDup")(
                type("ClsB", (), {"b": staticmethod(b)})
            )


# ---------------------------------------------------------------------------
# Guard: connection
# ---------------------------------------------------------------------------


class TestConnectionGuard:
    @pytest.mark.asyncio
    async def test_valid_token_binds_claims_and_runs(self, token_factory):
        resolver = FakeResolver(allowed=True)
        bound = AsyncMock(return_value="ok")
        handler = wrap_socket_handler(bound, conn_spec(), resolver,
                                      sio_mock(), NS, True)
        tok = token_factory()

        res = await handler(SID, {"HTTP_COOKIE": f"access_token={tok}"})

        assert res == "ok"
        session = get_session(NS, SID)
        assert session is not None and session["sub"] == "fake"

    @pytest.mark.asyncio
    async def test_resolver_false_rejects_handshake(self, token_factory):
        resolver = FakeResolver(allowed=False)
        bound = AsyncMock()
        handler = wrap_socket_handler(bound, conn_spec(), resolver,
                                      sio_mock(), NS, True)

        with pytest.raises(ConnectionRefusedError):
            await handler(SID, {})

        assert get_session(NS, SID) is None
        bound.assert_not_called()

    @pytest.mark.asyncio
    async def test_failed_connect_handler_does_not_leave_session(self):
        resolver = FakeResolver(allowed=True)
        bound = AsyncMock(side_effect=RuntimeError("handler failed"))
        handler = wrap_socket_handler(bound, conn_spec(), resolver,
                                      sio_mock(), NS, True)

        with pytest.raises(RuntimeError):
            await handler(SID, {})

        assert get_session(NS, SID) is None


# ---------------------------------------------------------------------------
# Guard: eventos
# ---------------------------------------------------------------------------


def make_event_handler(resolver: FakeResolver, sio):
    bound = AsyncMock(return_value="ran")
    handler = wrap_socket_handler(bound, evt_spec(), resolver, sio, NS, True)
    return handler, bound


@pytest.fixture()
def live_session():
    bind_session(NS, SID, {"role": 1})
    yield
    cleanup_session(NS, SID)


class TestEventGuard:
    @pytest.mark.asyncio
    async def test_no_session_denied(self):
        resolver = FakeResolver(True)
        sio = sio_mock()
        handler, bound = make_event_handler(resolver, sio)

        result = await handler("ghost", {})

        assert result is None and not bound.called
        args = sio.emit.await_args.args
        assert args[0] == "socket_error" and args[1]["code"] == "no_session"

    @pytest.mark.asyncio
    async def test_forbidden_when_resolver_denies(self, live_session):
        resolver = FakeResolver(False)
        sio = sio_mock()
        handler, bound = make_event_handler(resolver, sio)

        await handler(SID, {"x": 1})

        assert not bound.called
        last = sio.emit.await_args_list[-1].args[1]
        assert last["code"] == "forbidden" and last["name"] == "s.subscribe"

    @pytest.mark.asyncio
    async def test_allowed_executes_with_context(self, live_session):
        resolver = FakeResolver(True)
        sio = sio_mock()
        handler, bound = make_event_handler(resolver, sio)

        await handler(SID, {"x": 1})

        assert bound.called
        ctx = resolver.calls[-1]
        assert ctx.claims is not None
        assert ctx.claims["role"] == 1 and ctx.data == {"x": 1}


class TestUndocumentedGuard:
    @pytest.mark.asyncio
    async def test_emits_undocumented_event(self):
        sio = sio_mock()
        guard = make_undocumented_guard(sio, NS, "mystery", "TC")

        await guard("sid-9", {"a": 1})

        args = sio.emit.await_args.args
        assert args[0] == "socket_error" and args[1]["code"] == "undocumented_event"


class TestSessionCleanup:
    def test_unbind_missing_is_safe(self):
        unbind_session("/nope", "nobody")  # no crash


# ---------------------------------------------------------------------------
# AuthSocketShield (app resolver)
# ---------------------------------------------------------------------------


class PermissionResultShim:
    """Sustituto mínimo del schema PermissionResult."""

    def __init__(self, id: int = 51):
        self.id = id


class FakeSessions:
    def __init__(self, active: bool = True) -> None:
        self.active = active

    async def is_active(self, sid: str | None) -> bool:
        return self.active and sid == "session-abc"


def use_sessions(resolver: AuthSocketShield, active: bool = True) -> None:
    from src.modules.auth.client_sessions.services import ClientSessionService

    resolver.ClientSessionService = cast(
        ClientSessionService, FakeSessions(active=active)
    )


@pytest.fixture()
def shield():
    AuthSocketShield._cache.clear()
    resolver = AuthSocketShield()
    use_sessions(resolver)
    return resolver


class TestAuthSocketShield:
    @pytest.mark.asyncio
    async def test_connection_valid_token_returns_claims(self, shield, token_factory):
        tok = token_factory(sub="u9", role=3)
        ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p",
                            environ={"HTTP_COOKIE": f"access_token={tok}"})

        assert await shield.resolve_socket(ctx) is True
        assert ctx.claims is not None
        assert ctx.claims["sub"] == "u9" and ctx.claims["role"] == 3

    @pytest.mark.asyncio
    async def test_connection_invalid_token_false(self, shield):
        ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p",
                            environ={"HTTP_COOKIE": "access_token=nope"})

        assert await shield.resolve_socket(ctx) is False

    @pytest.mark.asyncio
    async def test_event_forbidden_without_permission_link(self, shield):
        perms = AsyncMock()
        perms.get_permission.return_value = PermissionResultShim(id=51)
        perms.check_role_has_permission.return_value = False
        setattr(shield, "PermissionsService", perms)

        ctx = SocketContext(name="s.x", action="subscribe", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p", data=None,
                            claims={"role": 999, "sid": "session-abc", "exp": 9_999_999_999})

        assert await shield.resolve_socket(ctx) is False

    @pytest.mark.asyncio
    async def test_event_allowed_with_link_and_cached(self, shield):
        perms = AsyncMock()
        perms.get_permission.return_value = PermissionResultShim(id=51)
        perms.check_role_has_permission.return_value = True
        setattr(shield, "PermissionsService", perms)

        ctx = SocketContext(name="s.x", action="subscribe", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p", data=None,
                            claims={"role": 1, "sid": "session-abc", "exp": 9_999_999_999})

        assert await shield.resolve_socket(ctx) is True
        assert await shield.resolve_socket(ctx) is True
        assert perms.get_permission.await_count == 1
        assert perms.check_role_has_permission.await_count == 1

    @pytest.mark.asyncio
    async def test_exception_fails_closed(self, shield):
        perms = AsyncMock()
        perms.get_permission.side_effect = RuntimeError("db down")
        setattr(shield, "PermissionsService", perms)

        ctx = SocketContext(name="s.x", action="subscribe", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p", data=None, claims={"role": 1})

        assert await shield.resolve_socket(ctx) is False




# ---------------------------------------------------------------------------
# Token extraction from handshake auth (extension)
# ---------------------------------------------------------------------------


def test_socket_token_extractor_has_one_context_argument():
    import inspect

    from core.security.shield import socket as socket_module

    assert list(inspect.signature(access_token_from_socket).parameters) == ["ctx"]
    assert not hasattr(socket_module, "extract_access_token")
    assert not hasattr(socket_module, "access_token_from_handshake")


def token_context(auth=None, environ=None):
    return SocketContext(
        name="x", action="connection", type_str="socket", context="C",
        scopes=None, sid="sid", namespace="/", environ=environ, auth=auth,
    )


class TestSocketTokenExtraction:
    def test_helper_token_key(self, token_factory):
        tok = token_factory()
        assert access_token_from_socket(token_context(auth={"token": tok})) == tok

    def test_helper_access_token_key(self, token_factory):
        tok = token_factory()
        assert access_token_from_socket(token_context(auth={"access_token": tok})) == tok

    def test_helper_bearer_authorization(self, token_factory):
        tok = token_factory()
        assert access_token_from_socket(token_context(auth={"Authorization": "Bearer " + tok})) == tok
        assert access_token_from_socket(token_context(auth={"authorization": "Bearer " + tok})) == tok

    def test_helper_cookie_fallback(self, token_factory):
        tok = token_factory()
        assert access_token_from_socket(token_context(environ={"HTTP_COOKIE": "access_token=" + tok})) == tok

    def test_helper_auth_precedence_over_cookie(self, token_factory):
        t1 = token_factory(sub="a")
        t2 = token_factory(sub="b")
        assert access_token_from_socket(token_context(
            environ={"HTTP_COOKIE": "access_token=" + t2}, auth={"token": t1}
        )) == t1

    def test_helper_missing_empty_invalid(self):
        assert access_token_from_socket(token_context()) is None
        assert access_token_from_socket(token_context(auth={})) is None
        assert access_token_from_socket(token_context(auth={"token": ""})) is None
        assert access_token_from_socket(token_context(auth={"token": 123})) is None
        assert access_token_from_socket(token_context(auth="not-a-dict")) is None
        assert access_token_from_socket(token_context(environ={"HTTP_COOKIE": "access_token="})) is None

    def test_helper_valid_cookie_invalid_auth_rejected(self, token_factory):
        tok = token_factory()
        assert access_token_from_socket(token_context(
            environ={"HTTP_COOKIE": "access_token=" + tok}, auth={"token": ""}
        )) is None

    def test_helper_malformed_auth_never_raises(self):
        for payload in [None, 42, [], {"Authorization": "Basic abc"}, {"token": None}]:
            try:
                access_token_from_socket(token_context(auth=payload, environ={"HTTP_COOKIE": "garbage"}))
            except Exception as e:
                raise AssertionError("raised " + str(e))

    def test_helper_context_object(self, token_factory):
        tok = token_factory()
        ctx = SocketContext(
            name="x", action="connection", type_str="socket", context="C",
            scopes=None, sid="sid", namespace="/", environ={}, auth={"token": tok},
        )
        assert access_token_from_socket(ctx) == tok


@pytest.mark.asyncio
class TestAuthSocketShieldHandshakeAuth:
    async def test_connection_auth_token_key(self, shield, token_factory):
        tok = token_factory(sub="u9", role=3)
        ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p", environ={}, auth={"token": tok})
        assert await shield.resolve_socket(ctx) is True
        assert ctx.claims is not None
        assert ctx.claims["sub"] == "u9"

    async def test_connection_auth_access_token_key(self, shield, token_factory):
        tok = token_factory(sub="u7", role=2)
        ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p", environ={}, auth={"access_token": tok})
        assert await shield.resolve_socket(ctx) is True

    async def test_connection_auth_bearer(self, shield, token_factory):
        tok = token_factory(sub="u8", role=1)
        ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p", environ={}, auth={"Authorization": "Bearer " + tok})
        assert await shield.resolve_socket(ctx) is True

    async def test_connection_missing_empty_invalid_rejected(self, shield):
        for auth in [None, {}, {"token": ""}, {"token": "nope"}]:
            ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                                context="P2pSockets", scopes=None, sid=SID,
                                namespace="/p2p", environ={}, auth=auth)
            assert await shield.resolve_socket(ctx) is False

    async def test_connection_cookie_regression(self, shield, token_factory):
        tok = token_factory(sub="uc", role=4)
        ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                            context="P2pSockets", scopes=None, sid=SID,
                            namespace="/p2p",
                            environ={"HTTP_COOKIE": "access_token=" + tok}, auth=None)
        assert await shield.resolve_socket(ctx) is True
        assert ctx.claims is not None
        assert ctx.claims["sub"] == "uc"

    async def test_malformed_auth_never_raises(self, shield):
        for auth in [42, "str", [], {"token": None}]:
            ctx = SocketContext(name="s.p2p", action="connection", type_str="socket",
                                context="P2pSockets", scopes=None, sid=SID,
                                namespace="/p2p", environ={"HTTP_COOKIE": "garbage"}, auth=auth)
            try:
                await shield.resolve_socket(ctx)
            except Exception as e:
                raise AssertionError("raised " + str(e))


@pytest.mark.asyncio
class TestSessionRevocationOnSockets:
    async def test_handshake_rejects_a_revoked_session(self, shield, token_factory):
        tok = token_factory()
        use_sessions(shield, active=False)
        ctx = SocketContext(
            name="s.p2p", action="connection", type_str="socket",
            context="P2pSockets", scopes=None, sid=SID, namespace="/p2p",
            environ={"HTTP_COOKIE": f"access_token={tok}"},
        )

        assert await shield.resolve_socket(ctx) is False

    async def test_handshake_rejects_a_legacy_token_without_sid(
        self, shield, token_factory
    ):
        tok = token_factory(sid=None)
        ctx = SocketContext(
            name="s.p2p", action="connection", type_str="socket",
            context="P2pSockets", scopes=None, sid=SID, namespace="/p2p",
            environ={"HTTP_COOKIE": f"access_token={tok}"},
        )

        assert await shield.resolve_socket(ctx) is False

    async def test_event_denied_after_the_session_is_revoked(self, shield):
        perms = AsyncMock()
        perms.get_permission.return_value = PermissionResultShim(id=51)
        perms.check_role_has_permission.return_value = True
        shield.PermissionsService = perms
        use_sessions(shield, active=False)
        ctx = SocketContext(
            name="s.x", action="subscribe", type_str="socket",
            context="P2pSockets", scopes=None, sid=SID, namespace="/p2p",
            data=None,
            claims={"role": 1, "sid": "session-abc", "exp": 9_999_999_999},
        )

        assert await shield.resolve_socket(ctx) is False
        perms.check_role_has_permission.assert_not_awaited()




def test_rebinding_a_socket_moves_it_to_its_new_session():
    bind_session("/ws", "s1", {"sid": "old-session"})
    bind_session("/ws", "s1", {"sid": "new-session"})

    assert session_sockets.get("old-session", set()) == set()
    assert session_sockets["new-session"] == {("/ws", "s1")}


@pytest.mark.asyncio
async def test_revoked_session_disconnects_only_its_own_connections():
    server = AsyncMock()
    set_socket_server(server)
    bind_session("/ws", "s1", {"sid": "session-a"})
    bind_session("/ws", "s2", {"sid": "session-a"})
    bind_session("/ws", "s3", {"sid": "session-b"})
    bind_session("/other", "s4", {"sid": "session-a"})

    disconnected = await disconnect_session_sockets("session-a")

    assert disconnected == 3
    assert {call.args[0] for call in server.disconnect.await_args_list} == {
        "s1",
        "s2",
        "s4",
    }
    assert get_session("/other", "s4") is None
    assert get_session("/ws", "s1") is None
    assert get_session("/ws", "s2") is None
    assert get_session("/ws", "s3") is not None
    assert session_sockets["session-b"] == {("/ws", "s3")}
    assert all(
        call.args[1]["code"] == "session_revoked"
        for call in server.emit.await_args_list
    )
