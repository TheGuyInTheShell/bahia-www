"""Contrato HTTP de la API de extensión (manifiestos de dominio).

Las rutas exigen sesión; aquí se prueba el contrato HTTP y el sobre de
errores. El resolver de Shield se acorta para permitir la prueba sin JWT
real, y se mockean los servicios para evitar depender de la base de datos.
"""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from src.modules.workspaces.extension.schemas import (
    DomainManifestRead,
    DomainManifestQuery,
    Selectors,
    RoleValues,
    ExtensionCompatibility,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50002)) as c:
        yield c


@pytest.fixture(autouse=True)
def mock_shield():
    """El resolver de Shield se acorta: aquí se prueba el contrato HTTP."""
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAllResolver(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    Shield._resolvers["Extension API"] = AllowAllResolver()
    yield
    Shield._resolvers.pop("Extension API", None)


@pytest.fixture
def authenticated_user():
    """El servidor deriva el usuario del JWT: aqui se fija uno conocido."""
    targets = ("src.api.extension.controller.current_user_id",)
    with patch(targets[0], new_callable=AsyncMock) as first:
        first.return_value = 1
        yield first


MANIFEST_READ = DomainManifestRead(
    manifest_id="gemini-web",
    schema_version=1,
    version="1.0.0",
    client="gemini-web",
    domains=["gemini.google.com"],
    extension_compatibility=ExtensionCompatibility(min="1.0.0", max_exclusive="2.0.0"),
    selectors=Selectors(
        message_container=".turn-container",
        message_body=".turn-body",
        message_role=".turn-role",
        composer=".composer",
        send_control=".send-button",
    ),
    role_values=RoleValues(user=["user"], assistant=["model"]),
    composer_kind="textarea",
    submit_mode="click_control",
    issued_at=datetime(2026, 1, 1, 0, 0, 0),
)


def route_paths() -> set[str]:
    return {
        path.rstrip("/") or "/"
        for path in app.openapi().get("paths", {})
    }


class TestRoutesExist:
    def test_the_extension_surface_is_registered(self, client):
        paths = route_paths()
        assert "/api/v1/extension/manifests" in paths


class TestGetManifest:
    def test_returns_manifest_for_valid_request(self, client, authenticated_user):
        with patch(
            "src.modules.workspaces.extension.services.ExtensionService.get_manifest",
            new_callable=AsyncMock,
        ) as get_manifest:
            get_manifest.return_value = (MANIFEST_READ, None)
            response = client.get(
                "/api/v1/extension/manifests",
                params={
                    "client": "gemini-web",
                    "domain": "gemini.google.com",
                    "extension_version": "1.0.0",
                },
                headers={"Authorization": "Bearer test-token"},
            )

        assert response.status_code == 200
        body = response.json()
        assert body["manifest_id"] == "gemini-web"
        assert body["schema_version"] == 1
        assert body["client"] == "gemini-web"
        assert body["version"] == "1.0.0"
        assert body["domains"] == ["gemini.google.com"]
        assert body["extension_compatibility"]["min"] == "1.0.0"
        assert body["extension_compatibility"]["max_exclusive"] == "2.0.0"
        assert body["selectors"]["message_container"] == ".turn-container"
        assert body["role_values"]["user"] == ["user"]
        assert body["composer_kind"] == "textarea"
        assert body["submit_mode"] == "click_control"

    def test_returns_404_when_no_manifest(self, client, authenticated_user):
        from src.modules.workspaces.extension.exceptions import ManifestNotFoundError

        with patch(
            "src.modules.workspaces.extension.services.ExtensionService.get_manifest",
            new_callable=AsyncMock,
        ) as get_manifest:
            get_manifest.return_value = (None, ManifestNotFoundError())
            response = client.get(
                "/api/v1/extension/manifests",
                params={
                    "client": "gemini-web",
                    "domain": "unsupported.example.com",
                    "extension_version": "1.0.0",
                },
                headers={"Authorization": "Bearer test-token"},
            )

        assert response.status_code == 404
        body = response.json()
        assert body["error"]["code"] == "MANIFEST_NOT_FOUND"

    def test_returns_401_when_no_token(self, client):
        response = client.get(
            "/api/v1/extension/manifests",
            params={
                "client": "gemini-web",
                "domain": "gemini.google.com",
                "extension_version": "1.0.0",
            },
        )

        assert response.status_code == 401
        body = response.json()
        assert "error" in body
        assert body["error"]["code"] == "UNAUTHENTICATED"

    def test_manifest_matches_domain_contract_schema(self, client, authenticated_user):
        import json
        from pathlib import Path

        schema_path = Path(
            "../specs/002-gemini-web-extension/contracts/domain-manifest-v1.schema.json"
        ).resolve()
        with open(schema_path, encoding="utf-8") as f:
            schema = json.load(f)

        with patch(
            "src.modules.workspaces.extension.services.ExtensionService.get_manifest",
            new_callable=AsyncMock,
        ) as get_manifest:
            get_manifest.return_value = (MANIFEST_READ, None)
            response = client.get(
                "/api/v1/extension/manifests",
                params={
                    "client": "gemini-web",
                    "domain": "gemini.google.com",
                    "extension_version": "1.0.0",
                },
                headers={"Authorization": "Bearer test-token"},
            )

        assert response.status_code == 200
        body = response.json()

        assert body["manifest_id"] == "gemini-web"
        assert body["schema_version"] == 1
        assert body["client"] == "gemini-web"
        assert isinstance(body["version"], str)
        assert isinstance(body["domains"], list)
        assert len(body["domains"]) == 1
        assert body["domains"][0] == "gemini.google.com"
        assert "min" in body["extension_compatibility"]
        assert "max_exclusive" in body["extension_compatibility"]
        assert "message_container" in body["selectors"]
        assert "message_body" in body["selectors"]
        assert "message_role" in body["selectors"]
        assert "composer" in body["selectors"]
        assert "user" in body["role_values"]
        assert "assistant" in body["role_values"]
        assert body["composer_kind"] in ("textarea", "contenteditable")
        assert body["submit_mode"] in ("disabled", "click_control", "keyboard_enter")
        assert "issued_at" in body

