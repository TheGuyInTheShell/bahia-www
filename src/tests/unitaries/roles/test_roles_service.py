import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.modules.roles.services import RolesService
from src.modules.roles.schemas import RQRole, RQUpdateRole
from src.tests.unitaries.conftest import create_mock_role, create_mock_user


class TestRolesService:

    @pytest.mark.asyncio
    async def test_create_role(self, mock_db):
        mock_role = create_mock_role(id=1, name="admin")
        
        with patch("src.modules.roles.models.Role.save", new_callable=AsyncMock) as mock_save:
            mock_save.return_value = mock_role
            
            service = RolesService()
            payload = RQRole(name="admin", description="Admin role", level=1)
            
            result, error = await service.create_role(rq_role=payload, db=mock_db)
            
            assert error is None
            assert result is not None
            assert result.id == 1
            assert result.name == "admin"
            mock_save.assert_called_once_with(mock_db)

    @pytest.mark.asyncio
    async def test_get_role_by_name_found(self, mock_db):
        mock_role = create_mock_role(id=1, name="admin")
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_role
        
        with patch("src.modules.roles.models.Role.find_by_colunm", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = mock_result
            
            service = RolesService()
            result, error = await service.get_role_by_name("admin", db=mock_db)
            
            assert error is None
            assert result is not None
            assert result.name == "admin"
            mock_find.assert_called_once_with(mock_db, "name", "admin")

    @pytest.mark.asyncio
    async def test_get_role_by_name_not_found(self, mock_db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        
        with patch("src.modules.roles.models.Role.find_by_colunm", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = mock_result
            
            service = RolesService()
            result, error = await service.get_role_by_name("unknown", db=mock_db)
            
            assert error is None
            assert result is None

    @pytest.mark.asyncio
    async def test_update_role_success(self, mock_db):
        mock_role = create_mock_role(id=1, name="admin")
        
        with patch("src.modules.roles.models.Role.find_one", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = mock_role
            
            service = RolesService()
            payload = RQUpdateRole(name="superadmin", description="Super", level=99)
            
            result, error = await service.update_role(role_id=1, payload=payload, db=mock_db)
            
            assert error is None
            assert result is not None
            assert result.name == "superadmin"
            assert result.level == 99
            mock_find.assert_called_once_with(mock_db, 1)
            mock_db.commit.assert_called_once()
            mock_db.refresh.assert_called_once_with(mock_role)

    @pytest.mark.asyncio
    async def test_update_role_not_found(self, mock_db):
        with patch("src.modules.roles.models.Role.find_one", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = None
            
            service = RolesService()
            payload = RQUpdateRole(name="superadmin")
            
            result, error = await service.update_role(role_id=999, payload=payload, db=mock_db)
            
            assert result is None
            assert error is not None
            assert getattr(error, "status_code", None) == 404
            assert error.message == "Role not found"

    @pytest.mark.asyncio
    async def test_delete_role_success(self, mock_db):
        mock_role = create_mock_role(id=1, name="admin")
        
        with patch("src.modules.roles.models.Role.find_one", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = mock_role
            
            with patch("src.modules.roles.models.Role.delete", new_callable=AsyncMock) as mock_delete:
                service = RolesService()
                
                result, error = await service.delete_role(role_id=1, db=mock_db)
                
                assert error is None
                assert result is None
                mock_find.assert_called_once_with(mock_db, 1)
                mock_delete.assert_called_once_with(mock_db, 1)
                mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_assign_role_to_user_success(self, mock_db):
        mock_user = create_mock_user(id=1)
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_user
        
        mock_db.execute.return_value = mock_result
        
        service = RolesService()
        result, error = await service.assign_role_to_user(user_id=1, role_id=2, db=mock_db)
        
        assert error is None
        assert mock_user.role_ref == 2
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_assign_role_to_user_not_found(self, mock_db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        
        mock_db.execute.return_value = mock_result
        
        service = RolesService()
        result, error = await service.assign_role_to_user(user_id=999, role_id=2, db=mock_db)
        
        assert result is None
        assert error is not None
        assert getattr(error, "status_code", None) == 404
        assert error.message == "User not found"

    @pytest.mark.asyncio
    async def test_get_role_by_id_found(self, mock_db):
        mock_role = create_mock_role(id=1, name="admin")

        with patch("src.modules.roles.models.Role.find_one", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = mock_role

            service = RolesService()
            result, error = await service.get_role_by_id(role_id=1, db=mock_db)

            assert error is None
            assert result is not None
            assert result.id == 1
            assert result.name == "admin"
            mock_find.assert_called_once_with(mock_db, 1)

    @pytest.mark.asyncio
    async def test_get_role_by_id_not_found(self, mock_db):
        with patch("src.modules.roles.models.Role.find_one", new_callable=AsyncMock) as mock_find:
            mock_find.return_value = None

            service = RolesService()
            result, error = await service.get_role_by_id(role_id=999, db=mock_db)

            assert result is None
            assert error is None

    @pytest.mark.asyncio
    async def test_search_users_not_in_role(self, mock_db):
        mock_user = create_mock_user(id=2, username="other")
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = [mock_user]
        mock_result.scalars.return_value = mock_scalars
        mock_db.execute.return_value = mock_result

        service = RolesService()
        result, error = await service.search_users_not_in_role(
            role_id=1, query="other", db=mock_db,
        )

        assert error is None
        assert result is not None
        assert len(result) == 1
        assert result[0].username == "other"

    @pytest.mark.asyncio
    async def test_search_users_not_in_role_empty(self, mock_db):
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        mock_db.execute.return_value = mock_result

        service = RolesService()
        result, error = await service.search_users_not_in_role(
            role_id=1, query="nobody", db=mock_db,
        )

        assert error is None
        assert result is not None
        assert len(result) == 0
