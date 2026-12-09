import json
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.api.options.types import (
    OpenRouterSettingsResponse,
    OpenRouterSettingsUpdate,
)
from src.modules.ai.configuration import (
    DEFAULT_OPENROUTER_SETTINGS,
    AIConfigurationService,
    OpenRouterSettings,
)
from src.modules.options.models import Options
from src.modules.options.repository import OptionsRepository


def test_default_openrouter_settings_include_the_api_root_and_embedding_model():
    settings = OpenRouterSettings()

    assert settings.model_dump() == DEFAULT_OPENROUTER_SETTINGS
    assert settings.base_url == "https://openrouter.ai/api/v1"
    assert settings.classifier_model is None
    assert settings.commit_normalizer_model is None
    assert (settings.embedding_model, settings.embedding_version, settings.embedding_dimensions) == (
        "baai/bge-m3", "1", 1024
    )


BUDGET_FIELDS = ("find_budget", "search_budget", "search_one_budget", "synthesis_budget")


def test_rejects_invalid_research_and_synthesis_budgets():
    invalid_values = [-1, True, "2", 1.5]
    for field in BUDGET_FIELDS:
        for value in invalid_values:
            with pytest.raises(ValidationError):
                OpenRouterSettings.model_validate({field: value})
            with pytest.raises(ValidationError):
                OpenRouterSettingsUpdate.model_validate({field: value})


def test_defaults_preserve_mode_budget_order():
    settings = OpenRouterSettings()

    assert settings.find_budget == 3
    assert settings.search_budget == 4
    assert settings.search_one_budget == 2
    assert settings.synthesis_budget == 1
    assert settings.search_budget > settings.search_one_budget
    for field in BUDGET_FIELDS:
        assert DEFAULT_OPENROUTER_SETTINGS[field] == getattr(settings, field)
    assert settings.model_dump() == DEFAULT_OPENROUTER_SETTINGS


def test_update_and_response_include_the_four_budgets():
    update = OpenRouterSettingsUpdate(
        find_budget=3,
        search_budget=4,
        search_one_budget=2,
        synthesis_budget=1,
    )

    assert update.model_dump(exclude_unset=True) == {
        "find_budget": 3,
        "search_budget": 4,
        "search_one_budget": 2,
        "synthesis_budget": 1,
    }
    response = OpenRouterSettingsResponse(**OpenRouterSettings().model_dump())
    assert response.find_budget == 3
    assert response.search_budget == 4
    assert response.search_one_budget == 2
    assert response.synthesis_budget == 1


@pytest.mark.parametrize(
    "value",
    [
        {"base_url": "file:///tmp/evil", "embedding_dimensions": 1024},
        {"base_url": "https://openrouter.ai/api/v1/chat/completions"},
        {"base_url": "https://127.0.0.1/api/v1"},
        {"base_url": "https://evil.example/api/v1"},
        {"embedding_dimensions": 0},
        {"embedding_dimensions": True},
    ],
)
def test_openrouter_settings_reject_invalid_configuration(value):
    with pytest.raises(ValidationError):
        OpenRouterSettings.model_validate(value)


@pytest.mark.asyncio
async def test_missing_openrouter_option_is_seeded_without_a_classifier_default():
    repository = AsyncMock()
    repository.get_or_create.return_value = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS)}
    )()
    with patch("core.lib.decorators.repositories.resolve", return_value=repository):
        service = AIConfigurationService()

    db = AsyncMock()
    result, error = await service.get_openrouter_settings(db=db)

    assert error is None
    assert result == OpenRouterSettings()
    repository.get_or_create.assert_awaited_once_with(
        name="openrouter",
        context="ai",
        value=json.dumps(DEFAULT_OPENROUTER_SETTINGS, separators=(",", ":")),
        db=db,
    )


@pytest.mark.asyncio
async def test_malformed_saved_openrouter_json_is_reported_not_replaced_by_defaults():
    repository = AsyncMock()
    repository.get_or_create.return_value = type("Option", (), {"value": "{"})()
    with patch("core.lib.decorators.repositories.resolve", return_value=repository):
        service = AIConfigurationService()

    result, error = await service.get_openrouter_settings(db=AsyncMock())

    assert result is None
    assert error is not None


@pytest.mark.asyncio
async def test_existing_openrouter_values_are_preserved_and_partial_updates_merge():
    existing = {
        **DEFAULT_OPENROUTER_SETTINGS,
        "classifier_model": "chosen/chat-model",
        "embedding_dimensions": 768,
    }
    option = type("Option", (), {"value": json.dumps(existing), "id": 17})()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    with patch("core.lib.decorators.repositories.resolve", return_value=repository):
        service = AIConfigurationService()

    result, error = await service.update_openrouter_settings(
        {"embedding_version": "2"}, db=AsyncMock()
    )

    assert error is None
    assert result.classifier_model == "chosen/chat-model"
    assert result.embedding_model == "baai/bge-m3"
    assert result.embedding_dimensions == 768
    assert result.embedding_version == "2"
    saved = json.loads(repository.update_option.call_args.args[3])
    assert saved["classifier_model"] == "chosen/chat-model"


@pytest.mark.asyncio
async def test_legacy_null_classifier_update_preserves_the_saved_model():
    stored = {**DEFAULT_OPENROUTER_SETTINGS, "classifier_model": "chosen/chat-model"}
    option = type("Option", (), {"value": json.dumps(stored), "id": 17})()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository

    result, error = await service.update_openrouter_settings(
        {"classifier_model": None, "embedding_version": "2"}, db=AsyncMock()
    )

    assert error is None
    assert result.classifier_model == "chosen/chat-model"
    assert result.embedding_version == "2"
    saved = json.loads(repository.update_option.call_args.args[3])
    assert saved["classifier_model"] == "chosen/chat-model"
    assert saved["embedding_version"] == "2"


@pytest.mark.asyncio
async def test_explicit_clear_classifier_flag_persists_null():
    stored = {**DEFAULT_OPENROUTER_SETTINGS, "classifier_model": "chosen/chat-model"}
    option = type("Option", (), {"value": json.dumps(stored), "id": 17})()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository

    result, error = await service.update_openrouter_settings(
        {"clear_classifier_model": True}, db=AsyncMock()
    )

    assert error is None
    assert result.classifier_model is None
    assert json.loads(repository.update_option.call_args.args[3])["classifier_model"] is None


@pytest.mark.asyncio
async def test_cannot_select_and_clear_classifier_in_one_update():
    from src.modules.ai.catalog import CatalogModel, ModelCatalogResult

    stored = {**DEFAULT_OPENROUTER_SETTINGS, "classifier_model": "chosen/chat-model"}
    option = type("Option", (), {"value": json.dumps(stored), "id": 17})()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.list_models = AsyncMock(
        return_value=(
            ModelCatalogResult(
                data=[
                    CatalogModel(
                        id="vendor/other-classifier",
                        name="Other classifier",
                        input_modalities=["text"],
                        output_modalities=["text"],
                        supported_parameters=["response_format"],
                        compatible=True,
                    )
                ]
            ),
            None,
        )
    )

    result, error = await service.update_openrouter_settings(
        {
            "classifier_model": "vendor/other-classifier",
            "clear_classifier_model": True,
        },
        db=AsyncMock(),
    )

    assert result is None
    assert error is not None
    assert "cannot select and clear" in error.message.casefold()
    repository.update_option.assert_not_awaited()


@pytest.mark.asyncio
async def test_classifier_model_string_still_selects_a_model():
    from src.modules.ai.catalog import CatalogModel, ModelCatalogResult

    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 17}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.list_models = AsyncMock(
        return_value=(
            ModelCatalogResult(
                data=[
                    CatalogModel(
                        id="vendor/classifier",
                        name="Classifier",
                        input_modalities=["text"],
                        output_modalities=["text"],
                        supported_parameters=["response_format"],
                        compatible=True,
                    )
                ]
            ),
            None,
        )
    )

    result, error = await service.update_openrouter_settings(
        {"classifier_model": "vendor/classifier"}, db=AsyncMock()
    )

    assert error is None
    assert result.classifier_model == "vendor/classifier"
    assert json.loads(repository.update_option.call_args.args[3])["classifier_model"] == (
        "vendor/classifier"
    )


@pytest.mark.asyncio
async def test_partial_update_never_writes_a_stale_cached_snapshot():
    stored = {
        **DEFAULT_OPENROUTER_SETTINGS,
        "classifier_model": "chosen/chat-model",
    }
    option = type("Option", (), {"value": json.dumps(stored), "id": 17})()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    stale_cache = AsyncMock()
    stale_cache.get.return_value = {
        **DEFAULT_OPENROUTER_SETTINGS,
        "classifier_model": None,
    }
    with patch("core.lib.decorators.repositories.resolve", return_value=repository):
        service = AIConfigurationService()

    result, error = await service.update_openrouter_settings(
        {"embedding_version": "2"}, db=AsyncMock(), cache=stale_cache
    )

    assert error is None
    assert result.classifier_model == "chosen/chat-model"
    saved = json.loads(repository.update_option.call_args.args[3])
    assert saved["classifier_model"] == "chosen/chat-model"
    stale_cache.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_repository_get_or_create_is_idempotent_for_the_unique_context_name():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(cast(Table, Options.__table__).create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository = OptionsRepository()

    async with session_factory() as db:
        first = await repository.get_or_create(
            "openrouter", "ai", json.dumps(DEFAULT_OPENROUTER_SETTINGS), db=db
        )
        await db.commit()
        second = await repository.get_or_create(
            "openrouter", "ai", "{\"embedding_model\":\"edited/model\"}", db=db
        )

    await engine.dispose()
    assert first.id == second.id
    assert second.value == json.dumps(DEFAULT_OPENROUTER_SETTINGS)


@pytest.mark.asyncio
async def test_update_rejects_an_unverified_decision_model_as_classifier():
    from src.modules.ai.catalog import CatalogModel, ModelCatalogResult

    option = type(
        "Option",
        (),
        {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1},
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.list_models = AsyncMock(return_value=(ModelCatalogResult(data=[]), None))

    result, error = await service.update_openrouter_settings(
        {"classifier_model": "typesafe/jev-1.13"}, db=AsyncMock()
    )

    assert result is None
    assert error is not None
    repository.update_option.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_accepts_a_compatible_commit_normalizer_model():
    from src.modules.ai.catalog import CatalogModel, ModelCatalogResult

    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.list_models = AsyncMock(
        return_value=(
            ModelCatalogResult(
                data=[
                    CatalogModel(
                        id="vendor/chat-model",
                        name="Chat model",
                        input_modalities=["text"],
                        output_modalities=["text"],
                        supported_parameters=["response_format"],
                        compatible=True,
                    )
                ]
            ),
            None,
        )
    )

    result, error = await service.update_openrouter_settings(
        {"commit_normalizer_model": "vendor/chat-model"}, db=AsyncMock()
    )

    assert error is None
    assert result.commit_normalizer_model == "vendor/chat-model"
    assert service.list_models.await_args is not None
    assert service.list_models.await_args.args[0] == "commit-normalizer"


@pytest.mark.asyncio
async def test_update_rejects_a_commit_normalizer_model_outside_the_catalog():
    from src.modules.ai.catalog import ModelCatalogResult

    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.list_models = AsyncMock(return_value=(ModelCatalogResult(data=[]), None))

    result, error = await service.update_openrouter_settings(
        {"commit_normalizer_model": "vendor/unknown"}, db=AsyncMock()
    )

    assert result is None
    assert error is not None
    repository.update_option.assert_not_awaited()


@pytest.mark.parametrize(
    "mapping",
    [
        {"document": ""},
        {"document": "a..b"},
        {"document": "a."},
        {"unknown": "a.b"},
    ],
)
def test_openrouter_settings_reject_invalid_mapping_paths(mapping):
    with pytest.raises(ValidationError):
        OpenRouterSettings.model_validate({"commit_normalizer_mapping": mapping})


@pytest.mark.asyncio
async def test_mapping_is_saved_and_invalidated_in_the_cache():
    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository

    class FakeCache:
        def __init__(self):
            self.data = {}

        async def get(self, key):
            return self.data.get(key)

        async def set(self, key, value, ttl=300):
            self.data[key] = value

        async def delete(self, key):
            self.data.pop(key, None)

    cache = FakeCache()

    result, error = await service.update_openrouter_settings(
        {"commit_normalizer_mapping": {"document": "result.document"}},
        db=AsyncMock(),
        cache=cache,
    )

    assert error is None
    assert result.commit_normalizer_mapping == {"document": "result.document"}
    saved = json.loads(repository.update_option.call_args.args[3])
    assert saved["commit_normalizer_mapping"] == {"document": "result.document"}
    assert "ai:openrouter:settings" not in cache.data


@pytest.mark.asyncio
async def test_cached_settings_avoid_the_repository_read():
    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository

    class FakeCache:
        def __init__(self):
            self.data = {}

        async def get(self, key):
            return self.data.get(key)

        async def set(self, key, value, ttl=300):
            self.data[key] = value

        async def delete(self, key):
            self.data.pop(key, None)

    cache = FakeCache()
    first, _ = await service.get_openrouter_settings(db=AsyncMock(), cache=cache)
    repository.get_or_create.reset_mock()

    second, _ = await service.get_openrouter_settings(db=AsyncMock(), cache=cache)

    assert first == second
    repository.get_or_create.assert_not_awaited()


@pytest.mark.asyncio
async def test_incomplete_cached_snapshot_does_not_erase_persisted_fields():
    stored = {
        **DEFAULT_OPENROUTER_SETTINGS,
        "classifier_model": "chosen/chat-model",
    }
    option = type("Option", (), {"value": json.dumps(stored), "id": 1})()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    service = AIConfigurationService()
    service.OptionsRepository = repository

    class FakeCache:
        def __init__(self):
            self.data = {}

        async def get(self, key):
            return self.data.get(key)

        async def set(self, key, value, ttl=300):
            self.data[key] = value

    legacy = {key: value for key, value in stored.items() if key != "classifier_model"}
    cache = FakeCache()
    cache.data["ai:openrouter:settings"] = legacy

    result, error = await service.get_openrouter_settings(db=AsyncMock(), cache=cache)

    assert error is None
    assert result.classifier_model == "chosen/chat-model"
    assert cache.data["ai:openrouter:settings"]["classifier_model"] == "chosen/chat-model"


@pytest.mark.asyncio
async def test_embedding_identity_change_marks_existing_workspace_indexes_stale():
    from src.modules.ai.catalog import CatalogModel, ModelCatalogResult

    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    embeddings = AsyncMock()
    embeddings.mark_all_stale.return_value = (1, None)
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.EmbeddingService = embeddings
    service.list_models = AsyncMock(
        return_value=(
            ModelCatalogResult(
                data=[
                    CatalogModel(
                        id="baai/bge-m3",
                        name="BGE M3",
                        input_modalities=["text"],
                        output_modalities=["embedding"],
                        supported_parameters=[],
                        compatible=False,
                    )
                ]
            ),
            None,
        )
    )

    result, error = await service.update_openrouter_settings(
        {"embedding_dimensions": 768}, db=AsyncMock()
    )

    assert error is None
    assert result.embedding_dimensions == 768
    embeddings.mark_all_stale.assert_awaited_once()


@pytest.mark.asyncio
async def test_unchanged_embedding_identity_does_not_mark_indexes_stale():
    option = type(
        "Option", (), {"value": json.dumps(DEFAULT_OPENROUTER_SETTINGS), "id": 1}
    )()
    repository = AsyncMock()
    repository.get_or_create.return_value = option
    repository.get_by_context_and_name.return_value = option
    embeddings = AsyncMock()
    service = AIConfigurationService()
    service.OptionsRepository = repository
    service.EmbeddingService = embeddings

    result, error = await service.update_openrouter_settings(
        {"embedding_dimensions": 1024}, db=AsyncMock()
    )

    assert error is None
    assert result.embedding_dimensions == 1024
    embeddings.mark_all_stale.assert_not_awaited()
