"""App bahía: permisos y contrato de lectura.

La app es de solo lectura. Las rutas exigen el permiso `bahia.read` y
ninguna muta datos.
"""

import pytest
from fastapi.testclient import TestClient

from main import app

BAHIA_ROUTES = [
    "/bahia/",
    "/bahia/workspaces/",
    "/bahia/commands/",
    "/bahia/users/",
    "/bahia/files/",
]

BAHIA_API_ROUTES = [
    "/api/v1/bahia/overview",
    "/api/v1/bahia/workspaces",
    "/api/v1/bahia/sessions",
    "/api/v1/bahia/commands",
    "/api/v1/bahia/files",
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50003), follow_redirects=False) as c:
        yield c


@pytest.fixture
def admin_resolver():
    """Concede el permiso de administración durante la prueba."""
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    contexts = ("Bahia WEB", "Bahia API")
    originals = {context: Shield._resolvers.get(context) for context in contexts}
    for context in contexts:
        Shield._resolvers[context] = AllowAll()
    yield
    for context, original in originals.items():
        if original:
            Shield._resolvers[context] = original
        else:
            Shield._resolvers.pop(context, None)


class TestAuthentication:
    @pytest.mark.parametrize("route", BAHIA_ROUTES + BAHIA_API_ROUTES)
    def test_the_surface_is_closed_without_a_session(self, client, route):
        response = client.get(route)

        assert response.status_code in (302, 401)


class TestBahiaAccess:
    @pytest.mark.parametrize("route", BAHIA_ROUTES)
    def test_the_views_render_with_the_permission(self, client, admin_resolver, route):
        response = client.get(route)

        assert response.status_code == 200
        assert "Traceback" not in response.text

    @pytest.mark.parametrize("route", BAHIA_API_ROUTES)
    def test_the_endpoints_answer_with_the_permission(self, client, admin_resolver, route):
        response = client.get(route)

        assert response.status_code == 200
        assert response.json() is not None


class TestReadOnly:
    @pytest.mark.parametrize(
        "method,route",
        [
            ("post", "/api/v1/bahia/overview"),
            ("put", "/api/v1/bahia/workspaces"),
            ("delete", "/api/v1/bahia/workspaces"),
            ("post", "/api/v1/bahia/commands"),
            ("post", "/api/v1/bahia/files"),
        ],
    )
    def test_the_bahia_api_exposes_no_mutation(self, client, method, route):
        """La app bahía es de solo lectura."""
        response = getattr(client, method)(route)

        assert response.status_code == 405


class TestMenu:
    def test_the_app_is_a_menu_node(self):
        from src.app.context.menu import MenuShields

        tree = MenuShields.to_consume()

        assert "bahia" in tree
        assert set(tree["bahia"]["children"]) == {
            "overview",
            "workspaces",
            "commands",
            "laboratory",
            "users",
            "files",
            "areas",
        }

    def test_the_app_is_not_a_workspace_membership(self):
        """La app no es una membresía de workspace."""
        from src.modules.workspaces.capabilities import capabilities_for_role

        for role in ("reader", "editor", "owner"):
            assert "bahia" not in capabilities_for_role(role)
