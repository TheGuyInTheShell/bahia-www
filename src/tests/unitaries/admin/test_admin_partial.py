import json
import re
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.app.partials.admin.partial import AdminPartial
from src.modules.roles.schemas import RSRole, RSRoleWithStats, RSRoleWithStatsListPaginated
from src.modules.role_permissions.schemas import RSRolePermissions, RSPermissionDetail
from src.modules.permissions.schemas import PermissionPaginated, PermissionResult
from src.modules.users.schemas import RSUserBasic
from src.tests.unitaries.conftest import create_mock_role


def create_paginated_roles(roles: list[RSRoleWithStats]) -> RSRoleWithStatsListPaginated:
    return RSRoleWithStatsListPaginated(
        data=roles,
        total=len(roles),
        page=1,
        page_size=50,
        total_pages=1,
        has_next=False,
        has_prev=False,
    )


def create_role_with_stats(id: int = 1, name: str = "admin") -> RSRoleWithStats:
    return RSRoleWithStats(
        id=id,
        uid=f"role-{id}",
        name=name,
        description=f"{name} role",
        level=id,
        disabled=False,
        permissions_count=5,
        users_count=2,
    )


def create_permission_result(id: int = 1, name: str = "test.perm") -> PermissionResult:
    return PermissionResult(
        uid=f"perm-{id}",
        id=id,
        type="endpoint",
        name=name,
        action="read",
        description=f"Test permission {name}",
        context="TestContext",
    )


@pytest.fixture
def mock_request():
    request = MagicMock()
    request.state = MagicMock()
    request.state.csrf_token = "test-csrf-token"
    request.state.translator = lambda message_id, fallback=None, area=None: fallback or message_id
    return request


class TestAdminPartialRolesList:

    @pytest.mark.asyncio
    async def test_roles_list_returns_html(self, mock_request):
        roles = [create_role_with_stats(1, "admin"), create_role_with_stats(2, "cashier")]
        paginated = create_paginated_roles(roles)

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_all_roles = AsyncMock(return_value=(paginated, None))

        response = await partial.roles_list(mock_request, search="")

        assert response.status_code == 200
        assert "admin" in response.body.decode()
        assert "cashier" in response.body.decode()

    @pytest.mark.asyncio
    async def test_roles_list_empty(self, mock_request):
        paginated = create_paginated_roles([])

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_all_roles = AsyncMock(return_value=(paginated, None))

        response = await partial.roles_list(mock_request, search="nonexistent")

        assert response.status_code == 200
        assert "No roles found" in response.body.decode()

    @pytest.mark.asyncio
    async def test_roles_list_with_search(self, mock_request):
        roles = [create_role_with_stats(1, "admin")]
        paginated = create_paginated_roles(roles)

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_all_roles = AsyncMock(return_value=(paginated, None))

        response = await partial.roles_list(mock_request, search="admin")

        assert response.status_code == 200
        partial.RolesService.get_all_roles.assert_called_once_with(page=1, page_size=50, search="admin")


class TestAdminPartialRoleFormModal:

    @pytest.mark.asyncio
    async def test_form_modal_create_mode(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()

        response = await partial.role_form_modal(mock_request, role_id=None)

        assert response.status_code == 200
        body = response.body.decode()
        assert "Create new role" in body
        assert 'hx-post="/partials/admin/roles"' in body

    @pytest.mark.asyncio
    async def test_form_modal_edit_mode(self, mock_request):
        role = RSRole(id=1, uid="role-1", name="admin", description="Admin role", level=1)

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(role, None))

        response = await partial.role_form_modal(mock_request, role_id=1)

        assert response.status_code == 200
        body = response.body.decode()
        assert "Edit role" in body
        assert 'hx-put="/partials/admin/roles/1"' in body


class TestAdminPartialRoleDeleteModal:

    @pytest.mark.asyncio
    async def test_delete_modal_shows_role_name(self, mock_request):
        role = RSRole(id=1, uid="role-1", name="admin", description="Admin role", level=1)

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(role, None))
        partial.RolesService.get_all_users_by_role = AsyncMock(return_value=([], None))

        response = await partial.role_delete_modal(mock_request, role_id=1)

        assert response.status_code == 200
        body = response.body.decode()
        assert "admin" in body
        assert "Delete Role" in body

    @pytest.mark.asyncio
    async def test_delete_modal_not_found(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(None, None))

        response = await partial.role_delete_modal(mock_request, role_id=999)

        assert response.status_code == 200
        assert "Role not found" in response.body.decode()

    @pytest.mark.asyncio
    async def test_delete_modal_warns_about_users(self, mock_request):
        role = RSRole(id=1, uid="role-1", name="admin", description="Admin role", level=1)
        users = [RSUserBasic(id=1, uid="u1", username="john", email="j@t.com", full_name="John")]

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(role, None))
        partial.RolesService.get_all_users_by_role = AsyncMock(return_value=(users, None))

        response = await partial.role_delete_modal(mock_request, role_id=1)

        assert response.status_code == 200
        body = response.body.decode()
        assert "1 user" in body


class TestAdminPartialRoleDetails:

    @pytest.mark.asyncio
    async def test_role_details_returns_html(self, mock_request):
        role = RSRole(id=1, uid="role-1", name="admin", description="Admin role", level=1, disabled=False)

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(role, None))
        partial.RolesService.get_all_users_by_role = AsyncMock(return_value=([], None))
        partial.RolePermissionsService = MagicMock()
        partial.RolePermissionsService.get_role_permissions = AsyncMock(
            return_value=RSRolePermissions(role_id=1, role_name="admin", permissions=[])
        )

        response = await partial.role_details(mock_request, role_id=1)

        assert response.status_code == 200
        body = response.body.decode()
        assert "admin" in body
        assert "Admin role" in body
        assert "Active" in body

    @pytest.mark.asyncio
    async def test_role_details_not_found(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(None, None))

        response = await partial.role_details(mock_request, role_id=999)

        assert response.status_code == 200
        assert "Role not found" in response.body.decode()

    @pytest.mark.asyncio
    async def test_role_details_shows_disabled_status(self, mock_request):
        role = RSRole(id=1, uid="role-1", name="admin", description="Admin role", level=1, disabled=True)

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_role_by_id = AsyncMock(return_value=(role, None))
        partial.RolesService.get_all_users_by_role = AsyncMock(return_value=([], None))
        partial.RolePermissionsService = MagicMock()
        partial.RolePermissionsService.get_role_permissions = AsyncMock(
            return_value=RSRolePermissions(role_id=1, role_name="admin", permissions=[])
        )

        response = await partial.role_details(mock_request, role_id=1)

        assert response.status_code == 200
        body = response.body.decode()
        assert "Disabled" in body


class TestAdminPartialEditorData:

    @pytest.mark.asyncio
    async def test_editor_data_dispatches_event(self, mock_request):
        perms = [create_permission_result(1, "roles.read"), create_permission_result(2, "roles.write")]
        perm_paginated = PermissionPaginated(data=perms, total=2)

        role_perms = RSRolePermissions(
            role_id=1,
            role_name="admin",
            permissions=[RSPermissionDetail(id=1, name="roles.read", action="read", description="desc", type="endpoint")],
        )

        partial = AdminPartial.__new__(AdminPartial)
        partial.PermissionsService = MagicMock()
        partial.PermissionsService.get_all_paginated = AsyncMock(return_value=perm_paginated)
        partial.RolePermissionsService = MagicMock()
        partial.RolePermissionsService.get_role_permissions = AsyncMock(return_value=role_perms)

        response = await partial.role_editor_data(mock_request, role_id=1)

        assert response.status_code == 200
        trigger = json.loads(response.headers["HX-Trigger"])
        assert "permissions-loaded" in trigger
        assert len(trigger["permissions-loaded"]["permissions"]) == 2
        assert trigger["permissions-loaded"]["rolePermissions"] == [1]


class TestAdminPartialCreateRole:

    @pytest.mark.asyncio
    async def test_create_role_success(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.create_role = AsyncMock(return_value=(None, None))

        response = await partial.create_role(mock_request, name="newrole", description="desc", level=5)

        assert response.status_code == 200
        trigger = json.loads(response.headers["HX-Trigger"])
        assert "roles-list-refresh" in trigger
        assert trigger["notify"]["variant"] == "success"

    @pytest.mark.asyncio
    async def test_create_role_error(self, mock_request):
        error = MagicMock()
        error.message = "Duplicate level"

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.create_role = AsyncMock(return_value=(None, error))

        response = await partial.create_role(mock_request, name="dup", description="", level=1)

        assert response.status_code == 200
        assert response.headers.get("HX-Retarget") == "#role-form-error"
        assert "Duplicate level" in response.body.decode()


class TestAdminPartialUpdateRole:

    @pytest.mark.asyncio
    async def test_update_role_success(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.update_role = AsyncMock(return_value=(None, None))

        response = await partial.update_role(mock_request, role_id=1, name="updated", description="desc", level=2)

        assert response.status_code == 200
        trigger = json.loads(response.headers["HX-Trigger"])
        assert "roles-list-refresh" in trigger
        assert trigger["notify"]["variant"] == "success"


class TestAdminPartialDeleteRole:

    @pytest.mark.asyncio
    async def test_delete_role_success(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.delete_role = AsyncMock(return_value=(None, None))

        response = await partial.delete_role(mock_request, role_id=1)

        assert response.status_code == 200
        trigger = json.loads(response.headers["HX-Trigger"])
        assert "roles-list-refresh" in trigger
        assert trigger["notify"]["variant"] == "success"

    @pytest.mark.asyncio
    async def test_delete_role_error(self, mock_request):
        error = MagicMock()
        error.message = "Cannot delete"

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.delete_role = AsyncMock(return_value=(None, error))

        response = await partial.delete_role(mock_request, role_id=1)

        assert response.status_code == 200
        assert response.headers.get("HX-Retarget") == "#admin-delete-content"


class TestAdminPartialRoleUsers:

    @pytest.mark.asyncio
    async def test_role_users_with_results(self, mock_request):
        users = [
            RSUserBasic(id=1, uid="u1", username="john", email="j@t.com", full_name="John Doe"),
            RSUserBasic(id=2, uid="u2", username="jane", email="ja@t.com", full_name="Jane Doe"),
        ]

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_all_users_by_role = AsyncMock(return_value=(users, None))

        response = await partial.role_users(mock_request, role_id=1)

        assert response.status_code == 200
        body = response.body.decode()
        assert "John Doe" in body
        assert "Jane Doe" in body

    @pytest.mark.asyncio
    async def test_role_users_empty(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.get_all_users_by_role = AsyncMock(return_value=(None, None))

        response = await partial.role_users(mock_request, role_id=1)

        assert response.status_code == 200
        assert "No users with this role" in response.body.decode()


class TestAdminPartialSearchUsers:

    @pytest.mark.asyncio
    async def test_search_users_found(self, mock_request):
        users = [RSUserBasic(id=3, uid="u3", username="bob", email="b@t.com", full_name="Bob")]

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.search_users_not_in_role = AsyncMock(return_value=(users, None))

        response = await partial.search_users_not_in_role(mock_request, role_id=1, q="bob")

        assert response.status_code == 200
        body = response.body.decode()
        assert "Bob" in body
        assert "Assign" in body

    @pytest.mark.asyncio
    async def test_search_users_empty(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.search_users_not_in_role = AsyncMock(return_value=(None, None))

        response = await partial.search_users_not_in_role(mock_request, role_id=1, q="nobody")

        assert response.status_code == 200
        assert "No users found" in response.body.decode()


class TestAdminPartialAssignUser:

    @pytest.mark.asyncio
    async def test_assign_user_success(self, mock_request):
        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.assign_role_to_user = AsyncMock(return_value=(None, None))
        partial.RolesService.search_users_not_in_role = AsyncMock(return_value=(None, None))

        response = await partial.assign_user_to_role(mock_request, role_id=1, user_id=3, q="bob")

        assert response.status_code == 200
        trigger = json.loads(response.headers["HX-Trigger"])
        assert "roles-list-refresh" in trigger
        assert "users-tab-refresh" in trigger
        assert trigger["notify"]["variant"] == "success"

    @pytest.mark.asyncio
    async def test_assign_user_error(self, mock_request):
        error = MagicMock()
        error.message = "User not found"

        partial = AdminPartial.__new__(AdminPartial)
        partial.RolesService = MagicMock()
        partial.RolesService.assign_role_to_user = AsyncMock(return_value=(None, error))

        response = await partial.assign_user_to_role(mock_request, role_id=1, user_id=999, q="")

        assert response.status_code == 200
        assert "User not found" in response.body.decode()
