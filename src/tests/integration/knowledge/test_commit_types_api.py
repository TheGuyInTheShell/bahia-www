"""Tipos OKF que acepta el commit explícito a Knowledge.

La extensión construye su prompt de commit con este catálogo, así que debe
reflejar exactamente las categorías promocionables del backend.
"""

import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50015)) as c:
        yield c


@pytest.fixture
def allow_knowledge_api():
    """Concede el permiso de escritura durante la prueba."""
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    original = Shield._resolvers.get("Knowledge API")
    Shield._resolvers["Knowledge API"] = AllowAll()
    yield
    if original:
        Shield._resolvers["Knowledge API"] = original
    else:
        Shield._resolvers.pop("Knowledge API", None)


def test_the_commit_types_are_the_promotable_okf_types(client, allow_knowledge_api):
    response = client.get("/api/v1/knowledge/commit/types")

    assert response.status_code == 200
    assert response.json() == {
        "types": ["definition", "workflow", "report", "decision", "artifact"]
    }
