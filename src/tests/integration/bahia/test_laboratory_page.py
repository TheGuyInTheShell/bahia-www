"""Página del Laboratorio de comandos en el panel de bah-ia."""

import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50013), follow_redirects=True) as c:
        yield c


@pytest.fixture
def admin_session(monkeypatch):
    """Concede el permiso de administración durante la prueba."""
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    contexts = ("Bahia WEB",)
    originals = {context: Shield._resolvers.get(context) for context in contexts}
    for context in contexts:
        Shield._resolvers[context] = AllowAll()
    yield
    for context, original in originals.items():
        if original:
            Shield._resolvers[context] = original
        else:
            Shield._resolvers.pop(context, None)


@pytest.fixture
def menu(monkeypatch):
    """Menú determinista: el page test no crea una sesión de usuario real."""
    from src.domain.services.menu import MenuService

    async def get_menu_component(self, request, app=None):
        return (
            '<a class="menu-active" href="/bahia/laboratory">Laboratorio</a>'
        )

    monkeypatch.setattr(MenuService, "get_menu_component", get_menu_component)


def test_the_laboratory_page_renders_the_full_console(client, admin_session):
    response = client.get("/bahia/laboratory")

    assert response.status_code == 200
    body = response.text
    assert body.count("<html") == 1
    assert 'class="drawer lg:drawer-open"' in body
    assert "data-theme=" in body
    assert "Laboratorio de comandos" in body
    assert 'x-data="laboratoryPage()"' in body
    assert 'src="/app-static/ts/pages/bahia-laboratory.js"' in body
    assert 'src="/app-static/ts/index.js"' in body
    assert 'src="/app-static/ts/includes/toast.js"' in body
    assert "Entorno de prueba" in body
    assert "Acepto el aviso de exportación" in body
    assert "puede contener prompts, respuestas y fragmentos recuperados sensibles" in body
    assert "Solo se añade al chat de destino" in body
    assert "Confirmar commit" in body
    assert "Traza de la ejecución" in body
    assert '<option value="get">Lectura por referencias</option>' in body
    assert '<option value="mixed">Mixto</option>' in body
    assert body.count('<meta name="csrf-token" content="') == 1
    assert body.index('<meta name="csrf-token"') < body.index("</head>")


def test_the_sidebar_uses_the_shared_localized_menu(client, admin_session, menu):
    body = client.get("/bahia/laboratory").text

    assert 'href="/bahia/laboratory"' in body
    assert "Laboratorio" in body
    assert 'class="menu-active"' in body


def test_the_page_never_preapproves_a_commit(client, admin_session):
    body = client.get("/bahia/laboratory").text

    # La aprobación solo existe como acción explícita del usuario.
    assert 'action: "approve"' not in body
    assert "approve(run.id)" in body
    assert "Confirmar commit" in body
