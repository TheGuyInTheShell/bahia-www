from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import MissingGreenlet
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.exceptions.fiat import FiatValidationError
from src.domain.services.fiat import FiatConfigurationService
from src.modules.values.repository import ValuesRepository
from src.modules.values.repository_impl import ValuesService
from src.modules.values.schemas import RQValue, RQValueQuery


class _RefreshSensitiveValue:
    uid = "value-uid"
    id = 2
    name = "Bolívar"
    expression = "VES"
    type = "fiat"
    ref_business_entity = 1
    identifier = None

    def __init__(self):
        self.relationships_expired = False

    @property
    def meta(self):
        if self.relationships_expired:
            raise MissingGreenlet("relationship was expired by refresh")
        return []

    @property
    def balances(self):
        if self.relationships_expired:
            raise MissingGreenlet("relationship was expired by refresh")
        return []


class _CreateValueDB:
    def __init__(self):
        self.created_value = _RefreshSensitiveValue()
        self.pending_value: Any = None

    def add(self, value):
        self.pending_value = value

    async def flush(self):
        self.pending_value.id = self.created_value.id

    async def execute(self, statement):
        result = MagicMock()
        result.scalar_one_or_none.return_value = self.created_value
        return result

    async def commit(self):
        return None

    async def refresh(self, value):
        value.relationships_expired = True


@pytest.mark.asyncio
async def test_create_fiat_rejects_existing_identity_before_insert(monkeypatch):
    service = FiatConfigurationService()
    entity_id_mock = AsyncMock(return_value=(1, None))
    monkeypatch.setattr(service, "_entity_id", entity_id_mock)
    values_service_mock = SimpleNamespace(
        get_by_name_ref_and_type=AsyncMock(return_value=SimpleNamespace(id=7)),
        create_value_with_meta=AsyncMock(),
    )
    monkeypatch.setattr(service, "ValuesService", cast(ValuesService, values_service_mock))
    db = object()

    result, error = await service.create_fiat("Dolar", "USD", db=db)

    assert result is None
    assert isinstance(error, FiatValidationError)
    assert "already exists" in error.message
    entity_id_mock.assert_awaited_once_with("global", db=db)
    values_service_mock.get_by_name_ref_and_type.assert_awaited_once_with(
        "Dolar", 1, "fiat", db=db
    )
    values_service_mock.create_value_with_meta.assert_not_awaited()


@pytest.mark.asyncio
async def test_query_values_eager_loads_relationships_before_rsvalue_serialization():
    repository = ValuesRepository()
    db = AsyncMock()
    count_result = MagicMock()
    count_result.scalar.return_value = 0
    rows_result = MagicMock()
    rows_result.scalars.return_value.unique.return_value.all.return_value = []
    db.execute.side_effect = [count_result, rows_result]

    await repository.query_values(
        db,
        RQValueQuery(type="fiat", ref_business_entity=1),
    )

    data_statement = db.execute.await_args_list[1].args[0]

    assert len(data_statement._with_options) >= 2


@pytest.mark.asyncio
async def test_create_value_serializes_relationships_before_refresh_expires_them():
    db = _CreateValueDB()

    result = await ValuesService()._create_value_with_meta(
        RQValue(
            name="Bolívar",
            expression="VES",
            type="fiat",
            ref_business_entity=1,
        ),
        cast(AsyncSession, db),
    )

    assert result.id == 2
    assert result.meta == []
    assert result.balances == []
