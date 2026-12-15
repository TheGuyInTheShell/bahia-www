"""Contrato HTTP del ciclo de vida multi-Actor del workspace."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from src.modules.workspaces.actor.schemas import ActorProfileRead, ActorSummary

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
    """El resolver de Shield se acorta: aquA- se prueba el contrato HTTP."""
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


ACTOR = ActorProfileRead(
    id=11,
    workspace_id=7,
    user_id=1,
    title="Analista de operaciones",
    knowledge_description="Trabaja con el pipeline de datos y sus incidencias.",
    entry_requirements="",
)


def route_paths() -> set[str]:
    return {
        path.rstrip("/") or "/"
        for path in app.openapi().get("paths", {})
    }


def actor_payload() -> dict:
    return {
        "title": "Analista de operaciones",
        "knowledge_description": "Trabaja con el pipeline de datos y sus incidencias.",
    }


class TestActorRoutes:
    def test_the_actor_lifecycle_routes_are_published(self, client):
        paths = route_paths()
        assert "/api/v1/workspaces/{workspace_id}/actors" in paths
        assert "/api/v1/workspaces/{workspace_id}/actors/mine" in paths
        assert "/api/v1/workspaces/{workspace_id}/actors/{actor_id}" in paths


class TestCreateActor:
    def test_create_actor_uses_the_authenticated_user(self, client, authenticated_user):
        from src.modules.workspaces.actor.services import ActorService

        with patch.object(ActorService, "create_actor_profile", new_callable=AsyncMock) as create:
            create.return_value = (ACTOR, None)
            response = client.post(
                "/api/v1/workspaces/7/actors",
                json=actor_payload(),
            )

        assert response.status_code == 200
        assert response.json()["id"] == 11
        assert create.await_args is not None
        assert create.await_args.args[0:2] == (7, 1)

    def test_create_actor_returns_the_created_actor(self, client, authenticated_user):
        from src.modules.workspaces.actor.services import ActorService

        with patch.object(ActorService, "create_actor_profile", new_callable=AsyncMock) as create:
            create.return_value = (ACTOR, None)
            response = client.post(
                "/api/v1/workspaces/7/actors",
                json=actor_payload(),
            )

        assert response.status_code == 200
        assert response.json()["user_id"] == 1


class TestListOwnActors:
    def test_list_own_actors_returns_the_users_complete_profiles(
        self, client, authenticated_user
    ):
        from src.modules.workspaces.actor.services import ActorService

        with patch.object(ActorService, "list_own_actors", new_callable=AsyncMock) as list_own:
            list_own.return_value = ([ACTOR], None)
            response = client.get("/api/v1/workspaces/7/actors/mine")

        assert response.status_code == 200
        assert response.json() == [ACTOR.model_dump(mode="json")]
        assert list_own.await_args is not None
        assert list_own.await_args.args[0:2] == (7, 1)


class TestUpdateActor:
    def test_update_actor_of_another_user_is_denied(self, client, authenticated_user):
        from src.modules.workspaces.actor.services import ActorService
        from src.modules.workspaces.authorization.exceptions import ActorImpersonationError

        with patch.object(
            ActorService, "update_actor_profile", new_callable=AsyncMock
        ) as update:
            update.return_value = (None, ActorImpersonationError())
            response = client.patch(
                "/api/v1/workspaces/7/actors/10",
                json=actor_payload(),
            )

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ACTOR_IMPERSONATION_DENIED"
        assert update.await_args is not None
        assert update.await_args.args[0:3] == (10, 1, 7)

    def test_update_actor_returns_the_updated_actor(self, client, authenticated_user):
        from src.modules.workspaces.actor.services import ActorService

        updated = ActorProfileRead(
            id=10,
            workspace_id=7,
            user_id=1,
            title="Analista de operaciones",
            knowledge_description="Trabaja con el pipeline de datos y sus incidencias.",
            entry_requirements="",
        )
        with patch.object(ActorService, "update_actor_profile", new_callable=AsyncMock) as update:
            update.return_value = (updated, None)
            response = client.patch(
                "/api/v1/workspaces/7/actors/10",
                json=actor_payload(),
            )

        assert response.status_code == 200
        assert response.json()["id"] == 10
        assert update.await_args is not None
        assert update.await_args.args[0:3] == (10, 1, 7)

    def test_update_actor_accepts_a_partial_payload(self, client, authenticated_user):
        from src.modules.workspaces.actor.services import ActorService

        with patch.object(
            ActorService, "update_actor_profile", new_callable=AsyncMock
        ) as update:
            update.return_value = (ACTOR, None)
            response = client.patch(
                "/api/v1/workspaces/7/actors/10",
                json={"title": "Revisor"},
            )

        assert response.status_code == 200
        assert update.await_args is not None
        payload = update.await_args.args[3]
        assert payload.title == "Revisor"
        assert payload.knowledge_description is None


class TestDeleteActor:
    def test_delete_actor_delegates_with_the_authenticated_user(
        self, client, authenticated_user
    ):
        from src.modules.workspaces.actor.services import ActorService

        with patch.object(
            ActorService, "delete_actor_profile", new_callable=AsyncMock
        ) as delete:
            delete.return_value = (True, None)
            response = client.delete("/api/v1/workspaces/7/actors/10")

        assert response.status_code == 200
        assert response.json() == {"deleted": True}
        assert delete.await_args is not None
        assert delete.await_args.args[0:3] == (10, 1, 7)


class TestMemberVisibleSummaries:
    def test_list_actors_returns_summaries_without_descriptions(self, client, authenticated_user):
        from src.modules.workspaces.actor.services import ActorService

        summary = ActorSummary(
            id=10,
            workspace_id=7,
            user_id=1,
            title="Analista de operaciones",
        )
        with patch.object(ActorService, "list_actors", new_callable=AsyncMock) as list_actors:
            list_actors.return_value = ([summary], None)
            response = client.get("/api/v1/workspaces/7/actors")

        assert response.status_code == 200
        assert response.json() == [
            {
                "id": 10,
                "workspace_id": 7,
                "user_id": 1,
                "title": "Analista de operaciones",
            }
        ]
        assert list_actors.await_args is not None
        assert list_actors.await_args.args[0:2] == (7, 1)
