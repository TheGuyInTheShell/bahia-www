"""Pruebas unitarias del servicio de manifiestos de dominio (extensión)."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.modules.workspaces.extension.exceptions import ManifestNotFoundError
from src.modules.workspaces.extension.models import DomainManifest
from src.modules.workspaces.extension.repository import ExtensionRepository
from src.modules.workspaces.extension.services import ExtensionService
from src.modules.workspaces.extension.schemas import (
    DomainManifestRead,
    DomainManifestQuery,
    Selectors,
    RoleValues,
    ExtensionCompatibility,
)


def _make_manifest_row(workspace_id: int = 1) -> MagicMock:
    row = MagicMock(spec=DomainManifest)
    row.id = 1
    row.uid = "manifest-uid"
    row.workspace_id = workspace_id
    row.client = "gemini-web"
    row.manifest_id = "gemini-web"
    row.schema_version = 1
    row.version = "1.0.0"
    row.domains = ["gemini.google.com"]
    row.extension_compatibility_min = "1.0.0"
    row.extension_compatibility_max_exclusive = "2.0.0"
    row.selectors = {
        "message_container": ".turn-container",
        "message_body": ".turn-body",
        "message_role": ".turn-role",
        "composer": ".composer",
        "send_control": ".send-button",
    }
    row.role_values = {"user": ["user"], "assistant": ["model"]}
    row.composer_kind = "textarea"
    row.submit_mode = "click_control"
    row.issued_at = datetime(2026, 1, 1, 0, 0, 0)
    row.send_control = ".send-button"
    row.is_deleted = False
    return row


class TestVersionInRange:
    def test_version_within_range(self):
        from src.modules.workspaces.extension.repository import _version_in_range

        assert _version_in_range("1.0.0", "1.0.0", "2.0.0") is True
        assert _version_in_range("1.5.0", "1.0.0", "2.0.0") is True

    def test_version_below_min(self):
        from src.modules.workspaces.extension.repository import _version_in_range

        assert _version_in_range("0.9.0", "1.0.0", "2.0.0") is False

    def test_version_at_max_exclusive(self):
        from src.modules.workspaces.extension.repository import _version_in_range

        assert _version_in_range("2.0.0", "1.0.0", "2.0.0") is False


class TestExtensionRepository:
    @pytest.mark.asyncio
    async def test_get_published_manifest_checks_extension_compatibility(self, mock_db):
        repo = ExtensionRepository()
        row = _make_manifest_row()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [row]
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_published_manifest(
            client="gemini-web", domain="gemini.google.com",
            extension_version="2.0.0", installed_extension_version="2.0.0", db=mock_db,
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_get_published_manifest_is_global_not_workspace_scoped(self, mock_db):
        repo = ExtensionRepository()
        row = _make_manifest_row()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [row]
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_published_manifest(
            client="chatgpt-web",
            domain="chatgpt.com",
            extension_version="1.1.0",
            db=mock_db,
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_get_manifest_by_client_domain_returns_manifest(self, mock_db):
        repo = ExtensionRepository()
        row = _make_manifest_row()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [row]
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_manifest_by_client_domain(
            client="gemini-web",
            domain="gemini.google.com",
            extension_version="1.0.0",
            workspace_ids=[1],
            db=mock_db,
        )

        assert result is not None
        assert isinstance(result, DomainManifestRead)
        assert result.client == "gemini-web"
        assert result.version == "1.0.0"
        assert result.domains == ["gemini.google.com"]

    @pytest.mark.asyncio
    async def test_get_manifest_by_client_domain_domain_mismatch(self, mock_db):
        repo = ExtensionRepository()
        row = _make_manifest_row()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [row]
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_manifest_by_client_domain(
            client="gemini-web",
            domain="other-domain.com",
            extension_version="1.0.0",
            workspace_ids=[1],
            db=mock_db,
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_get_manifest_by_client_domain_version_out_of_range(self, mock_db):
        repo = ExtensionRepository()
        row = _make_manifest_row()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [row]
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await repo.get_manifest_by_client_domain(
            client="gemini-web",
            domain="gemini.google.com",
            extension_version="2.0.0",
            workspace_ids=[1],
            db=mock_db,
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_get_manifest_by_client_domain_no_workspaces(self, mock_db):
        repo = ExtensionRepository()
        result = await repo.get_manifest_by_client_domain(
            client="gemini-web",
            domain="gemini.google.com",
            extension_version="1.0.0",
            workspace_ids=[],
            db=mock_db,
        )

        assert result is None


class TestExtensionService:
    @pytest.mark.asyncio
    async def test_get_manifest_success(self, mock_db):
        service = ExtensionService()
        manifest_read = DomainManifestRead(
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
            role_values=RoleValues(user={"user"}, assistant={"model"}),
            composer_kind="textarea",
            submit_mode="click_control",
            issued_at=datetime(2026, 1, 1, 0, 0, 0),
        )

        service.MembershipRepository.list_workspace_ids_for_user = AsyncMock(return_value=[1])
        service.ExtensionRepository.get_manifest_by_client_domain = AsyncMock(return_value=manifest_read)

        result, error = await service.get_manifest(
            query=DomainManifestQuery(
                client="gemini-web",
                domain="gemini.google.com",
                extension_version="1.0.0",
            ),
            user_id=1,
            db=mock_db,
        )

        assert error is None
        assert result == manifest_read

    @pytest.mark.asyncio
    async def test_get_manifest_no_workspaces(self, mock_db):
        service = ExtensionService()
        service.MembershipRepository.list_workspace_ids_for_user = AsyncMock(return_value=[])

        result, error = await service.get_manifest(
            query=DomainManifestQuery(
                client="gemini-web",
                domain="gemini.google.com",
                extension_version="1.0.0",
            ),
            user_id=1,
            db=mock_db,
        )

        assert result is None
        assert isinstance(error, ManifestNotFoundError)

    @pytest.mark.asyncio
    async def test_get_manifest_not_found(self, mock_db):
        service = ExtensionService()
        service.MembershipRepository.list_workspace_ids_for_user = AsyncMock(return_value=[1])
        service.ExtensionRepository.get_manifest_by_client_domain = AsyncMock(return_value=None)

        result, error = await service.get_manifest(
            query=DomainManifestQuery(
                client="gemini-web",
                domain="gemini.google.com",
                extension_version="1.0.0",
            ),
            user_id=1,
            db=mock_db,
        )

        assert result is None
        assert isinstance(error, ManifestNotFoundError)

