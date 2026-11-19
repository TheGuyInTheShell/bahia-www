"""Contrato HTTP de sesiones seleccionadas por Actor y destinatarios."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from src.modules.workspaces.session.schemas import ChatSessionRead, RecipientSessionRead

SHIELD_CONTEXTS = (
    "Workspaces API",
    "Invitations API",
    "Operations API",
    "Knowledge API",
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50001)) as c:
        yield c


@pytest.fixture(autouse=True)
def mock_shield():
    """El resolver de Shield se acorta: aquí se prueba el contrato HTTP."""
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAllResolver(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    originals = {context: Shield._resolvers.get(context) for context in SHIELD_CONTEXTS}
    for context in SHIELD_CONTEXTS:
        Shield._resolvers[context] = AllowAllResolver()
    yield
    for context, original in originals.items():
        if original:
            Shield._resolvers[context] = original
        else:
            Shield._resolvers.pop(context, None)


@pytest.fixture
def authenticated_user():
    """El servidor deriva el usuario del JWT: aquí se fija uno conocido."""
    with patch(
        "src.modules.users.services.UsersService.get_current_user_id",
        new_callable=AsyncMock,
    ) as current_user:
        current_user.return_value = (1, None)
        yield current_user


SESSION = ChatSessionRead(
    id=100,
    workspace_id=7,
    owner_user_id=1,
    actor_profile_id=11,
    kind="user",
    status="active",
)

RECIPIENT = RecipientSessionRead(
    session_id=100,
    actor_id=11,
    actor_title="Analista de operaciones",
    knowledge_description="Analiza operaciones y sus incidencias.",
    user_id=2,
    created_at=datetime(2026, 11, 3, 12, 0),
)


def route_paths() -> set[str]:
    return {
        path.rstrip("/") or "/"
        for path in app.openapi().get("paths", {})
    }


class TestSessionRoutes:
    def test_the_recipient_catalog_route_is_published(self, client):
        assert "/api/v1/workspaces/{workspace_id}/recipient-sessions" in route_paths()


class TestCreateSession:
    def test_a_session_requires_an_actor_profile_id(self, client, authenticated_user):
        from src.modules.workspaces.session.services import SessionService

        with patch.object(
            SessionService, "create_session", new_callable=AsyncMock
        ) as create:
            response = client.post("/api/v1/workspaces/7/sessions", json={})

        assert response.status_code == 422
        create.assert_not_called()

    def test_the_selected_actor_reaches_the_service(self, client, authenticated_user):
        from src.modules.workspaces.session.services import SessionService

        with patch.object(
            SessionService, "create_session", new_callable=AsyncMock
        ) as create:
            create.return_value = (SESSION, None)
            response = client.post(
                "/api/v1/workspaces/7/sessions",
                json={"actor_profile_id": 11},
            )

        assert response.status_code == 200
        assert response.json()["actor_profile_id"] == 11
        assert create.await_args is not None
        assert create.await_args.args[0:2] == (7, 1)
        assert create.await_args.args[2].actor_profile_id == 11

    def test_an_unowned_actor_is_denied(self, client, authenticated_user):
        from src.modules.workspaces.authorization.exceptions import (
            ActorImpersonationError,
        )
        from src.modules.workspaces.session.services import SessionService

        with patch.object(
            SessionService, "create_session", new_callable=AsyncMock
        ) as create:
            create.return_value = (None, ActorImpersonationError())
            response = client.post(
                "/api/v1/workspaces/7/sessions",
                json={"actor_profile_id": 99},
            )

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ACTOR_IMPERSONATION_DENIED"


class TestOwnSessions:
    def test_listing_sessions_uses_the_authenticated_user(self, client, authenticated_user):
        from src.modules.workspaces.session.services import SessionService

        with patch.object(
            SessionService, "list_sessions", new_callable=AsyncMock
        ) as list_sessions:
            list_sessions.return_value = ([SESSION], None)
            response = client.get("/api/v1/workspaces/7/sessions")

        assert response.status_code == 200
        assert list_sessions.await_args is not None
        assert list_sessions.await_args.args[0:2] == (7, 1)


class TestRecipientCatalog:
    def test_the_catalog_returns_the_exact_allowed_fields(self, client, authenticated_user):
        from src.modules.workspaces.session.services import SessionService

        with patch.object(
            SessionService, "list_recipient_sessions", new_callable=AsyncMock
        ) as list_recipients:
            list_recipients.return_value = ([RECIPIENT], None)
            response = client.get("/api/v1/workspaces/7/recipient-sessions")

        assert response.status_code == 200
        body = response.json()
        assert body == [RECIPIENT.model_dump(mode="json")]
        assert body[0]["knowledge_description"] == (
            "Analiza operaciones y sus incidencias."
        )
        assert set(body[0]) == {
            "session_id",
            "actor_id",
            "actor_title",
            "knowledge_description",
            "user_id",
            "created_at",
        }
        assert list_recipients.await_args is not None
        assert list_recipients.await_args.args[0:2] == (7, 1)

    def test_a_non_member_cannot_read_the_catalog(self, client, authenticated_user):
        from src.modules.workspaces.exceptions import CapabilityDeniedError
        from src.modules.workspaces.session.services import SessionService

        with patch.object(
            SessionService, "list_recipient_sessions", new_callable=AsyncMock
        ) as list_recipients:
            list_recipients.return_value = (None, CapabilityDeniedError())
            response = client.get("/api/v1/workspaces/7/recipient-sessions")

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "CAPABILITY_DENIED"
