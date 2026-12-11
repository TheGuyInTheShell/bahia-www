import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient

from main import app
from src.modules.roles.schemas import (
    RSRole,
    RSRoleWithStats,
    RSRoleWithStatsListPaginated,
)
from src.modules.role_permissions.schemas import RSRolePermissions
from src.modules.knowledge.area_access.schemas import RoleKnowledgeAreas


def create_mock_role_stats(id: int = 1, name: str = "admin") -> RSRoleWithStats:
    return RSRoleWithStats(
        id=id,
        uid=f"role-{id}",
        name=name,
        description=f"Role {name}",
        level=1,
        disabled=False,
        permissions_count=10,
        users_count=5,
    )


def create_mock_role(id: int = 1, name: str = "admin") -> RSRole:
    return RSRole(
        id=id,
        uid=f"role-{id}",
        name=name,
        description=f"Role {name}",
        level=1,
    )


class TestRolesAPI:

    @pytest.fixture(autouse=True)
    def mock_shield(self):
        from core.security.shield.shield import Shield
        from core.security.shield.provider import ResolverProvider
        
        class MockResolver(ResolverProvider):
            def resolve(self, *args, **kwargs):
                return True
                
        # Register the mock resolver for the RolesAPI context
        original = Shield._resolvers.get("RolesAPI")
        Shield._resolvers["RolesAPI"] = MockResolver()
        yield
        if original:
            Shield._resolvers["RolesAPI"] = original
        else:
            del Shield._resolvers["RolesAPI"]

    @pytest.fixture
    def mock_services(self):
        with patch("src.modules.roles.services.RolesService.get_all_roles", new_callable=AsyncMock) as m_get_all, \
             patch("src.modules.roles.services.RolesService.update_role", new_callable=AsyncMock) as m_update, \
             patch("src.modules.roles.services.RolesService.delete_role", new_callable=AsyncMock) as m_delete, \
             patch("src.modules.role_permissions.services.RolePermissionsService.get_role_permissions", new_callable=AsyncMock) as m_get_perms, \
             patch("src.modules.role_permissions.services.RolePermissionsService.sync_role_permissions", new_callable=AsyncMock) as m_sync_perms:

            yield {
                "get_all": m_get_all,
                "update": m_update,
                "delete": m_delete,
                "get_perms": m_get_perms,
                "sync_perms": m_sync_perms
            }

    def test_list_roles_api(self, client: TestClient, mock_services):
        mock_get_all = mock_services["get_all"]
        
        paginated_response = RSRoleWithStatsListPaginated(
            data=[create_mock_role_stats(1, "admin"), create_mock_role_stats(2, "user")],
            total=2,
            page=1,
            page_size=20,
            total_pages=1,
            has_next=False,
            has_prev=False,
        )
        mock_get_all.return_value = (paginated_response, None)

        response = client.get("/api/v1/roles/")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert len(data["data"]) == 2
        assert data["data"][0]["name"] == "admin"
        assert data["data"][1]["name"] == "user"

    def test_update_role_api(self, client: TestClient, mock_services):
        mock_update = mock_services["update"]
        
        mock_update.return_value = (create_mock_role(1, "superadmin"), None)

        payload = {
            "name": "superadmin",
            "description": "Super admin",
            "level": 99
        }
        response = client.put("/api/v1/roles/1", json=payload)
        
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "superadmin"
        assert data["level"] == 1  # returned from mock

    def test_delete_role_api(self, client: TestClient, mock_services):
        mock_delete = mock_services["delete"]
        
        mock_delete.return_value = (None, None)

        response = client.delete("/api/v1/roles/1")
        
        assert response.status_code == 200
        assert response.json() == {"success": True}

    def test_get_role_permissions_api(self, client: TestClient, mock_services):
        mock_get_perms = mock_services["get_perms"]
        
        mock_get_perms.return_value = RSRolePermissions(
            role_id=1,
            role_name="admin",
            permissions=[]
        )

        response = client.get("/api/v1/roles/1/permissions")
        
        assert response.status_code == 200
        data = response.json()
        assert data["role_id"] == 1
        assert data["role_name"] == "admin"

    def test_sync_role_permissions_api(self, client: TestClient, mock_services):
        mock_sync_perms = mock_services["sync_perms"]
        
        mock_sync_perms.return_value = RSRolePermissions(
            role_id=1,
            role_name="admin",
            permissions=[]
        )

        payload = {"permission_ids": [1, 2, 3]}
        response = client.put("/api/v1/roles/1/permissions", json=payload)
        
        assert response.status_code == 200
        data = response.json()
        assert data["role_id"] == 1

    def test_get_role_knowledge_areas_api(self, client: TestClient):
        areas = RoleKnowledgeAreas(
            role_id=1,
            areas=[],
            assigned_area_ids=[4],
        )
        with patch(
            "src.modules.roles.services.RolesService.get_role_by_id",
            new_callable=AsyncMock,
            return_value=(create_mock_role(), None),
        ), patch(
            "src.modules.knowledge.area_access.services.RoleKnowledgeAreaService.get_role_areas",
            new_callable=AsyncMock,
            return_value=(areas, None),
        ):
            response = client.get("/api/v1/roles/1/knowledge-areas")

        assert response.status_code == 200
        assert response.json()["assigned_area_ids"] == [4]

    def test_sync_role_knowledge_areas_api(self, client: TestClient):
        areas = RoleKnowledgeAreas(
            role_id=1,
            areas=[],
            assigned_area_ids=[4, 8],
        )
        with patch(
            "src.modules.roles.services.RolesService.get_role_by_id",
            new_callable=AsyncMock,
            return_value=(create_mock_role(), None),
        ), patch(
            "src.modules.knowledge.area_access.services.RoleKnowledgeAreaService.replace_role_areas",
            new_callable=AsyncMock,
            return_value=(areas, None),
        ) as replace:
            response = client.put(
                "/api/v1/roles/1/knowledge-areas",
                json={"area_ids": [4, 8]},
            )

        assert response.status_code == 200
        assert response.json()["assigned_area_ids"] == [4, 8]
        replace.assert_awaited_once_with(1, [4, 8])
