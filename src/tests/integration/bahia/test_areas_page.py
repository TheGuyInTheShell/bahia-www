"""UI de áreas: crear exige índice, editar no borra."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50011), follow_redirects=True) as c:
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


def _stub_service(monkeypatch, create_result, update_result=None, areas=()):
    from src.modules.knowledge.area.services import KnowledgeAreaService

    async def create_area(self, payload, user_id=0, db=None):
        return create_result

    async def update_area(self, area_id, payload, user_id=0, db=None):
        return update_result or create_result

    async def list_areas(self, category=None, db=None):
        return list(areas), None

    monkeypatch.setattr(KnowledgeAreaService, "create_area", create_area)
    monkeypatch.setattr(KnowledgeAreaService, "update_area", update_area)
    monkeypatch.setattr(KnowledgeAreaService, "list_areas", list_areas)


def test_areas_page_creates_a_folder_and_index(client, admin_session, monkeypatch):
    _stub_service(
        monkeypatch,
        (
            SimpleNamespace(
                id=1,
                index_path="definitions/sistemas/index.md",
            ),
            None,
        ),
    )

    response = client.post(
        "/bahia/areas",
        data={
            "category": "definitions",
            "slug": "sistemas",
            "title": "Sistemas",
            "description": "Conceptos y manuales técnicos de sistemas.",
        },
    )

    assert response.status_code in (200, 201)
    assert "definitions/sistemas/index.md" in response.text


def test_an_existing_folder_without_index_is_reported(
    client, admin_session, monkeypatch
):
    from src.modules.knowledge.area.exceptions import AreaAlreadyExistsError

    _stub_service(monkeypatch, (None, AreaAlreadyExistsError()))

    response = client.post(
        "/bahia/areas",
        data={
            "category": "definitions",
            "slug": "sistemas",
            "title": "Sistemas",
            "description": "Conceptos y manuales técnicos de sistemas.",
        },
    )

    assert "index.md" in response.text or "already exists" in response.text


def test_the_page_has_no_delete_action(client, admin_session, monkeypatch):
    _stub_service(monkeypatch, (None, None))

    body = client.get("/bahia/areas").text

    assert "delete" not in body.lower()
