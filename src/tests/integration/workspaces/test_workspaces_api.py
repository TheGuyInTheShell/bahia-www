"""Contrato HTTP de Workspaces.

Las rutas exigen sesión, el servidor deriva el usuario del JWT y los
errores viajan en el sobre que define el contrato.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from src.modules.workspaces.workspace.schemas import WorkspaceRead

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


WORKSPACE = WorkspaceRead(
    id=7,
    uid="ws-uid",
    slug="espacio",
    title="Espacio",
    description="",
    goals="",
    visibility="public",
    access_mode="read",
    owner_user_id=1,
    status="active",
    repo_ref="workspace/espacio",
)


def route_paths() -> set[str]:
    """Rutas publicadas, sin barra final para comparar sin ruido.

    El esquema OpenAPI es la fuente canónica: ``app.routes`` contiene
    routers incluidos, no las rutas finales.
    """
    return {
        path.rstrip("/") or "/"
        for path in app.openapi().get("paths", {})
    }


class TestRoutesExist:
    def test_the_workspaces_surface_is_registered(self, client):
        paths = route_paths()
        assert "/api/v1/workspaces" in paths
        assert "/api/v1/workspaces/{workspace_id}" in paths
        assert "/api/v1/workspaces/{workspace_id}/messages" in paths
        assert "/api/v1/workspaces/{workspace_id}/actor-profile" in paths
        assert "/api/v1/workspaces/{workspace_id}/invitations" in paths
        assert "/api/v1/invitations/redeem" in paths
        assert "/api/v1/operations/{operation_id}" in paths
        assert "/api/v1/knowledge/context/version" in paths
        assert "/api/v1/knowledge/areas" in paths
        assert "/api/v1/knowledge/areas/{category}/{slug}" in paths
        assert "/api/v1/knowledge/commit" in paths
        assert "/api/v1/knowledge/actor-profile" in paths


class TestAuthentication:
    def test_without_a_token_the_surface_is_unauthorized(self, client):
        with patch("src.modules.users.services.extract_access_token", return_value=None):
            response = client.get("/api/v1/workspaces")

        assert response.status_code == 401


class TestKnowledgeContext:
    def test_public_version_endpoint_returns_only_the_context_version(self, client):
        with patch(
            "src.modules.knowledge.area.services.KnowledgeAreaService.get_context",
            new_callable=AsyncMock,
            return_value=(
                type("Context", (), {"version": "sha256:abc123"})(),
                None,
            ),
        ):
            response = client.get("/api/v1/knowledge/context/version")

        assert response.status_code == 200
        assert response.json() == {"version": "sha256:abc123"}


class TestKnowledgeActorProfile:
    def test_get_actor_profile_uses_authenticated_user(self, client, authenticated_user):
        from src.modules.knowledge.actor.schemas import KnowledgeActorRead

        with patch(
            "src.modules.knowledge.actor.services.KnowledgeActorService.get_actor_profile",
            new_callable=AsyncMock,
        ) as get_profile:
            get_profile.return_value = (
                KnowledgeActorRead(
                    id=4,
                    user_id=1,
                    title="Investigadora",
                    knowledge_description="Explora procedencia.",
                ),
                None,
            )
            response = client.get("/api/v1/knowledge/actor-profile")

        assert response.status_code == 200
        assert response.json()["user_id"] == 1
        assert get_profile.await_args is not None
        assert get_profile.await_args.args[0] == 1

    def test_write_does_not_accept_user_id_from_client(self, client, authenticated_user):
        response = client.put(
            "/api/v1/knowledge/actor-profile",
            json={
                "user_id": 999,
                "title": "Investigadora",
                "knowledge_description": "Explora procedencia.",
            },
        )

        assert response.status_code == 422

    def test_write_uses_authenticated_user(self, client, authenticated_user):
        with patch(
            "src.modules.knowledge.actor.services.KnowledgeActorService.upsert_actor_profile",
            new_callable=AsyncMock,
        ) as upsert_profile:
            upsert_profile.return_value = (None, None)
            response = client.put(
                "/api/v1/knowledge/actor-profile",
                json={
                    "title": "Investigadora",
                    "knowledge_description": "Explora procedencia.",
                },
            )

        assert response.status_code == 200
        assert upsert_profile.await_args is not None
        assert upsert_profile.await_args.args[0] == 1


class TestWorkspaceLifecycle:
    def test_list_workspaces(self, client, authenticated_user):
        with patch(
            "src.modules.workspaces.workspace.services.WorkspaceService.list_workspaces",
            new_callable=AsyncMock,
        ) as list_workspaces:
            list_workspaces.return_value = ([], None)
            response = client.get("/api/v1/workspaces")

        assert response.status_code == 200
        assert response.json() == []
        assert list_workspaces.await_args is not None
        _, kwargs = list_workspaces.await_args
        assert "db" not in kwargs

    def test_create_workspace(self, client, authenticated_user):
        with patch(
            "src.modules.workspaces.workspace.services.WorkspaceService.create_workspace",
            new_callable=AsyncMock,
        ) as create_workspace:
            create_workspace.return_value = (WORKSPACE, None)
            response = client.post(
                "/api/v1/workspaces",
                json={"title": "Espacio", "visibility": "public", "access_mode": "read"},
            )

        assert response.status_code == 200
        assert response.json()["id"] == 7

    def test_join_requires_actor_profile_in_the_same_request(self, client, authenticated_user):
        from src.modules.workspaces.membership.schemas import MembershipRead

        with patch(
            "src.modules.workspaces.membership.services.MembershipService.join_workspace",
            new_callable=AsyncMock,
        ) as join_workspace:
            join_workspace.return_value = (
                MembershipRead(
                    id=9,
                    workspace_id=7,
                    user_id=1,
                    capabilities=["read"],
                    status="active",
                ),
                None,
            )
            response = client.post(
                "/api/v1/workspaces/7/join",
                json={
                    "title": "Analista",
                    "knowledge_description": "Conoce operaciones.",
                },
            )

        assert response.status_code == 200
        assert join_workspace.await_args is not None
        assert join_workspace.await_args.args[0:2] == (7, 1)
        payload = join_workspace.await_args.args[2]
        assert payload.title == "Analista"
        assert payload.knowledge_description == "Conoce operaciones."

    def test_archive_workspace(self, client, authenticated_user):
        with patch(
            "src.modules.workspaces.workspace.services.WorkspaceService.archive_workspace",
            new_callable=AsyncMock,
        ) as archive:
            archive.return_value = (WORKSPACE, None)
            response = client.post("/api/v1/workspaces/7/archive")

        assert response.status_code == 200
        archive.assert_awaited_once()


class TestErrorEnvelope:
    def test_domain_errors_use_the_contract_envelope(self, client, authenticated_user):
        from src.modules.workspaces.exceptions import CapabilityDeniedError

        with patch(
            "src.modules.workspaces.workspace.services.WorkspaceService.list_workspaces",
            new_callable=AsyncMock,
        ) as list_workspaces:
            list_workspaces.return_value = (None, CapabilityDeniedError())
            response = client.get("/api/v1/workspaces")

        assert response.status_code == 403
        body = response.json()
        assert "error" in body
        assert body["error"]["code"] == "CAPABILITY_DENIED"
        assert body["error"]["message"]
        assert "correlation_id" in body["error"]
        assert body["error"]["details"] == {}

    def test_the_correlation_id_of_the_request_is_preserved(
        self, client, authenticated_user
    ):
        from src.modules.workspaces.exceptions import CapabilityDeniedError

        with patch(
            "src.modules.workspaces.workspace.services.WorkspaceService.list_workspaces",
            new_callable=AsyncMock,
        ) as list_workspaces:
            list_workspaces.return_value = (None, CapabilityDeniedError())
            response = client.get(
                "/api/v1/workspaces", headers={"X-Correlation-Id": "abc-123"}
            )

        assert response.json()["error"]["correlation_id"] == "abc-123"


class TestIdempotencyHeader:
    def test_the_idempotency_key_reaches_the_service(self, client, authenticated_user):
        from src.modules.workspaces.message.schemas import MessageRead

        message = MessageRead(
            id=500,
            workspace_id=7,
            session_id=100,
            sender_user_id=1,
            sender_actor_id=10,
            recipient_session_id=200,
            recipient_actor_id=20,
            correlation_id=None,
            operation_id=None,
            body="hola",
            kind="request",
            status="persisted",
        )

        with patch(
            "src.modules.workspaces.message.services.MessageService.send_message",
            new_callable=AsyncMock,
        ) as send_message:
            send_message.return_value = (message, None)
            response = client.post(
                "/api/v1/workspaces/7/messages",
                json={"session_id": 100, "recipient_session_id": 200, "text": "hola"},
                headers={"Idempotency-Key": "clave-1"},
            )

        assert response.status_code == 200
        assert send_message.await_args is not None
        assert send_message.await_args.kwargs["idempotency_key"] == "clave-1"
