from unittest.mock import AsyncMock

import pytest


def test_options_page_route_is_registered(client):
    response = client.get("/options")

    assert response.status_code != 404


@pytest.fixture
def allow_options_page():
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    original = Shield._resolvers.get("Options administration")
    Shield._resolvers["Options administration"] = AllowAll()
    yield
    if original:
        Shield._resolvers["Options administration"] = original
    else:
        Shield._resolvers.pop("Options administration", None)


def test_options_page_renders_every_model_selector(client, allow_options_page):
    response = client.get("/options")

    assert response.status_code == 200
    assert 'id="classifier-model"' in response.text
    assert 'name="commit_normalizer_model"' in response.text
    assert "Modelo de lenguaje" in response.text or "Language model" in response.text
    assert 'id="commit-model"' in response.text
    assert 'id="embedding-model"' in response.text
    assert 'id="decision-models"' in response.text
    assert 'id="probe-model"' in response.text
    assert 'id="probe-panel"' in response.text
    assert 'id="mapping-document"' in response.text
    assert 'id="save-mapping"' in response.text
    assert 'id="oauth-clients-heading"' in response.text
    assert '<option value="notebooklm">' not in response.text
    assert "/app-static/ts/index.js" in response.text
    assert "/app-static/ts/pages/options.js?v=2" in response.text
    assert response.text.index("/app-static/ts/pages/options.js?v=2") < response.text.index(
        "/app-static/ts/index.js"
    )
    assert '<meta name="csrf-token" content="' in response.text


def test_oauth_client_profile_listing_never_returns_a_secret(
    client, allow_options_api, monkeypatch
):
    from core.lib.register.container import resolve
    from src.modules.auth.confidential_clients.schemas import OAuthClientProfile
    from src.modules.auth.confidential_clients.services import (
        ConfidentialOAuthClientService,
    )

    service = resolve(ConfidentialOAuthClientService)
    monkeypatch.setattr(
        service,
        "list_profiles",
        AsyncMock(
            return_value=(
                [
                    OAuthClientProfile(
                        provider="gemini",
                        name="Gemini personal",
                        client_id="bahia-gemini-generated",
                        redirect_uris=["https://gemini.example/callback"],
                        token_endpoint_auth_method="client_secret_post",
                    )
                ],
                None,
            )
        ),
    )

    response = client.get("/api/v1/options/oauth/clients")

    assert response.status_code == 200
    profile = response.json()[0]
    assert profile["client_id"] == "bahia-gemini-generated"
    assert "client_secret" not in profile
    assert "encrypted_secret" not in profile


def test_oauth_client_creation_returns_the_secret_once(
    client, allow_options_api, monkeypatch
):
    from core.lib.register.container import resolve
    from src.modules.auth.confidential_clients.schemas import CreatedOAuthClientProfile
    from src.modules.auth.confidential_clients.services import (
        ConfidentialOAuthClientService,
    )

    service = resolve(ConfidentialOAuthClientService)
    create = AsyncMock(
        return_value=(
            CreatedOAuthClientProfile(
                provider="perplexity",
                name="Perplexity",
                client_id="bahia-perplexity-generated",
                client_secret="one-time-test-secret",
                redirect_uris=["https://perplexity.example/callback"],
                token_endpoint_auth_method="client_secret_basic",
            ),
            None,
        )
    )
    monkeypatch.setattr(service, "create_profile", create)
    csrf_token = client.app.state.csrf.generate_token()
    client.cookies.set("csrf_token", csrf_token)

    response = client.post(
        "/api/v1/options/oauth/clients",
        json={
            "provider": "perplexity",
            "name": "Perplexity",
            "redirect_uris": ["https://perplexity.example/callback"],
            "token_endpoint_auth_method": "client_secret_basic",
        },
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 200
    assert response.json()["client_secret"] == "one-time-test-secret"
    assert response.json()["provider"] == "perplexity"
    create.assert_awaited_once()


def test_openrouter_api_routes_are_registered_and_do_not_allow_anonymous_reads(client):
    for path in (
        "/api/v1/options/ai/openrouter",
        "/api/v1/options/ai/models?capability=classifier",
    ):
        response = client.get(path)
        assert response.status_code in {401, 403}

    oauth_response = client.get("/api/v1/options/oauth/clients")
    assert oauth_response.status_code in {401, 403}


def test_probe_route_does_not_allow_anonymous_calls(client):
    response = client.post(
        "/api/v1/options/ai/openrouter/probe", json={"model": "vendor/model"}
    )

    assert response.status_code in {401, 403}


@pytest.fixture
def allow_options_api():
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    original = Shield._resolvers.get("Options API")
    Shield._resolvers["Options API"] = AllowAll()
    yield
    if original:
        Shield._resolvers["Options API"] = original
    else:
        Shield._resolvers.pop("Options API", None)


def test_openrouter_settings_api_returns_only_public_configuration(
    client, allow_options_api, monkeypatch
):
    from core.lib.register.container import resolve
    from src.modules.ai.configuration import AIConfigurationService
    from src.modules.ai.configuration import OpenRouterSettings

    settings = OpenRouterSettings(
        classifier_model="vendor/chat-model",
        commit_normalizer_model="vendor/normalizer",
        commit_normalizer_mapping={"document": "result.document"},
    )
    monkeypatch.setattr(
        AIConfigurationService,
        "get_openrouter_settings",
        AsyncMock(return_value=(settings, None)),
    )
    response = client.get("/api/v1/options/ai/openrouter")

    assert response.status_code == 200
    assert response.json()["base_url"] == "https://openrouter.ai/api/v1"
    assert response.json()["classifier_model"] == "vendor/chat-model"
    assert response.json()["commit_normalizer_model"] == "vendor/normalizer"
    assert response.json()["commit_normalizer_mapping"] == {
        "document": "result.document"
    }
    assert "OPENROUTER_API_KEY" not in response.text


def test_probe_api_returns_the_json_and_the_routed_model(
    client, allow_options_api, monkeypatch
):
    from src.modules.ai.normalizer.services import (
        CommitNormalizerProbeResult,
        CommitNormalizerService,
    )

    result = CommitNormalizerProbeResult(
        status="json",
        model="vendor/model",
        routed_model="vendor/routed",
        latency_ms=42,
        content='{"result":{"document":"texto"}}',
        payload={"result": {"document": "texto"}},
        message="",
    )
    monkeypatch.setattr(
        CommitNormalizerService,
        "probe",
        AsyncMock(return_value=(result, None)),
    )

    response = client.post(
        "/api/v1/options/ai/openrouter/probe", json={"model": "vendor/model"}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "json"
    assert data["routed_model"] == "vendor/routed"
    assert data["payload"] == {"result": {"document": "texto"}}
    assert data["latency_ms"] == 42


def test_openrouter_settings_api_passes_only_the_typed_update_fields(
    client, allow_options_api, monkeypatch
):
    from core.lib.register.container import resolve
    from src.modules.ai.configuration import AIConfigurationService
    from src.modules.ai.configuration import OpenRouterSettings

    settings = OpenRouterSettings(embedding_dimensions=768)
    update = AsyncMock(return_value=(settings, None))
    monkeypatch.setattr(AIConfigurationService, "update_openrouter_settings", update)
    csrf_token = client.app.state.csrf.generate_token()
    client.cookies.set("csrf_token", csrf_token)
    response = client.put(
        "/api/v1/options/ai/openrouter",
        json={"embedding_dimensions": 768},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 200
    assert update.await_args is not None
    assert update.await_args.args == ({"embedding_dimensions": 768},)
    assert "cache" in update.await_args.kwargs


def test_openrouter_settings_api_accepts_explicit_classifier_clear(
    client, allow_options_api, monkeypatch
):
    from core.lib.register.container import resolve
    from src.modules.ai.configuration import AIConfigurationService, OpenRouterSettings

    service = resolve(AIConfigurationService)
    update = AsyncMock(return_value=(OpenRouterSettings(), None))
    monkeypatch.setattr(service, "update_openrouter_settings", update)
    csrf_token = client.app.state.csrf.generate_token()
    client.cookies.set("csrf_token", csrf_token)
    response = client.put(
        "/api/v1/options/ai/openrouter",
        json={"clear_classifier_model": True},
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 200
    assert update.await_args is not None
    assert update.await_args.args == ({"clear_classifier_model": True},)


def test_openrouter_update_accepts_a_valid_openrouter_api_root(client, allow_options_api, monkeypatch):
    from core.lib.register.container import resolve
    from src.modules.ai.configuration import AIConfigurationService, OpenRouterSettings

    service = resolve(AIConfigurationService)
    monkeypatch.setattr(
        service,
        "update_openrouter_settings",
        AsyncMock(return_value=(OpenRouterSettings(), None)),
    )
    csrf_token = client.app.state.csrf.generate_token()
    client.cookies.set("csrf_token", csrf_token)

    response = client.put(
        "/api/v1/options/ai/openrouter",
        json={
            "base_url": "https://openrouter.ai/api/v1",
            "classifier_model": None,
            "embedding_model": "baai/bge-m3",
            "embedding_version": "1",
            "embedding_dimensions": 1024,
        },
        headers={"X-CSRF-Token": csrf_token},
    )

    assert response.status_code == 200, response.text


def test_openrouter_update_requires_a_csrf_header(client, allow_options_api, monkeypatch):
    from core.lib.register.container import resolve
    from src.modules.ai.configuration import AIConfigurationService, OpenRouterSettings

    service = resolve(AIConfigurationService)
    update = AsyncMock(return_value=(OpenRouterSettings(), None))
    monkeypatch.setattr(service, "update_openrouter_settings", update)

    response = client.put(
        "/api/v1/options/ai/openrouter",
        json={"embedding_dimensions": 1024},
    )

    assert response.status_code == 403
    update.assert_not_awaited()


def test_model_catalog_api_returns_typed_capability_metadata(
    client, allow_options_api, monkeypatch
):
    from core.lib.register.container import resolve
    from src.modules.ai.configuration import AIConfigurationService
    from src.modules.ai.catalog import CatalogModel, ModelCatalogResult

    catalog = ModelCatalogResult(
        data=[
            CatalogModel(
                id="typesafe/jev-1.13",
                name="TypeSafe: Jev 1.13",
                provider="TypeSafe",
                input_modalities=["text", "image"],
                output_modalities=["decisions"],
                supported_parameters=[],
                compatible=False,
                input_price_per_million=3.0,
                output_price_per_million=15.0,
            )
        ]
    )
    monkeypatch.setattr(
        AIConfigurationService,
        "list_models",
        AsyncMock(return_value=(catalog, None)),
    )

    response = client.get(
        "/api/v1/options/ai/models?capability=jev-decision&q=jev"
    )

    assert response.status_code == 200
    assert response.json()["data"][0]["output_modalities"] == ["decisions"]
    assert response.json()["data"][0]["compatible"] is False
    assert response.json()["data"][0]["input_price_per_million"] == 3.0
    assert response.json()["data"][0]["output_price_per_million"] == 15.0
