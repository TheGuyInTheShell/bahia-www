import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.modules.options.repository import OptionsRepository
from src.modules.options.schemas import Option
from src.modules.permissions.services import PermissionsService


def test_full_access_sync_targets_owner_and_unbootstrapped_admin_only():
    owner = SimpleNamespace(id=1, name="owner")
    admin = SimpleNamespace(id=2, name="admin")
    cashier = SimpleNamespace(id=3, name="cashier")

    assert PermissionsService._full_access_role_ids(
        [owner, admin, cashier],
        admin_bootstrapped_role_id=None,
    ) == {1, 2}

    assert PermissionsService._full_access_role_ids(
        [owner, admin, cashier],
        admin_bootstrapped_role_id=2,
    ) == {1}


def test_full_access_sync_is_case_insensitive_for_reserved_roles():
    roles = [
        SimpleNamespace(id=1, name="OWNER"),
        SimpleNamespace(id=2, name="Admin"),
        SimpleNamespace(id=3, name="cashier"),
    ]

    assert PermissionsService._full_access_role_ids(
        roles,
        admin_bootstrapped_role_id=2,
        admin_bootstrap_version=1,
    ) == {1}


def test_full_access_sync_reseeds_admin_when_bootstrap_version_changes():
    roles = [
        SimpleNamespace(id=1, name="owner"),
        SimpleNamespace(id=2, name="admin"),
    ]

    assert PermissionsService._full_access_role_ids(
        roles,
        admin_bootstrapped_role_id=2,
        admin_bootstrap_version=0,
    ) == {1, 2}


def test_shield_initialization_loads_all_models_before_permission_sync(monkeypatch):
    import main
    from core.security.shield.shield import Shield

    imported = []
    monkeypatch.setattr(
        "core.database.models_registry.import_models",
        lambda: imported.append(True),
    )
    monkeypatch.setattr(Shield, "scan", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        PermissionsService,
        "get_shield_sync_callback",
        lambda self, sessionAsync: lambda _registry: None,
    )

    app = SimpleNamespace(
        state=SimpleNamespace(addon_shield_sources=[]),
    )

    main.init_shield_permissions(app)

    assert imported == [True]


def test_admin_bootstrap_state_requires_versioned_value():
    assert PermissionsService._parse_admin_bootstrap_value(
        '{"role_id": 2, "version": 1}'
    ) == (1, 2)
    assert PermissionsService._parse_admin_bootstrap_value("2") == (None, None)


@pytest.mark.asyncio
async def test_options_repository_reads_system_option_by_context_and_name():
    row = SimpleNamespace(
        id=7,
        uid="option-7",
        name="permissions_admin_bootstrap",
        context="system_init",
        value='{"role_id": 2, "version": 1}',
    )
    result = SimpleNamespace(scalar_one_or_none=lambda: row)
    db = SimpleNamespace()
    db.execute = _async_result(result)

    repository = OptionsRepository.__new__(OptionsRepository)

    option = await repository.get_by_context_and_name(
        "system_init",
        "permissions_admin_bootstrap",
        db=db,
    )

    assert option == Option(
        id=7,
        uid="option-7",
        name="permissions_admin_bootstrap",
        context="system_init",
        value='{"role_id": 2, "version": 1}',
    )


def _async_result(result):
    async def execute(_statement):
        return result

    return execute


@pytest.mark.asyncio
async def test_options_repository_deletes_system_option_by_context_and_name():
    row = SimpleNamespace(
        id=7,
        uid="option-7",
        name="permissions_admin_bootstrap",
        context="system_init",
        value='{"role_id": 2, "version": 1}',
    )
    result = SimpleNamespace(scalar_one_or_none=lambda: row)
    db = SimpleNamespace()
    db.execute = _async_result(result)
    repository = OptionsRepository.__new__(OptionsRepository)

    with patch(
        "src.modules.options.repository.Options.delete",
        new=AsyncMock(),
    ) as delete:
        deleted = await repository.delete_by_context_and_name(
            "system_init",
            "permissions_admin_bootstrap",
            db=db,
        )

    assert deleted is True
    delete.assert_awaited_once_with(db, 7)


@pytest.mark.asyncio
async def test_get_permission_query_excludes_deleted_permissions():
    statements = []

    async def execute(statement):
        statements.append(statement)
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    db = SimpleNamespace(execute=execute)

    permission = await PermissionsService().get_permission(
        "inventory.dashboard.write",
        "InventoryWidgetsPartial",
        "write",
        "partial",
        db=db,
    )

    assert permission is None
    assert any(
        getattr(getattr(criteria, "left", None), "key", None) == "is_deleted"
        for criteria in statements[0]._where_criteria
    )


@pytest.mark.asyncio
async def test_paginated_permissions_query_excludes_deleted_permissions():
    statements = []

    async def execute(statement):
        statements.append(statement)
        if len(statements) == 1:
            return SimpleNamespace(scalar_one=lambda: 0)
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    db = SimpleNamespace(execute=execute)

    result = await PermissionsService().get_all_paginated(db=db)

    assert result.total == 0
    assert statements

    def where_criteria(statement):
        criteria = list(statement._where_criteria)
        for from_clause in statement._from_obj:
            element = getattr(from_clause, "element", None)
            criteria.extend(getattr(element, "_where_criteria", ()))
        return criteria

    assert all(
        any(
            getattr(getattr(criteria, "left", None), "key", None) == "is_deleted"
            for criteria in where_criteria(statement)
        )
        for statement in statements
    )
