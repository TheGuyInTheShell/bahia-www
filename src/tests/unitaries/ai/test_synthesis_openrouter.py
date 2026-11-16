"""Síntesis con el modelo de chat configurado en OpenRouter."""

import json

import pytest

from src.modules.ai.errors import (
    InvalidProviderOutputError,
    ProviderUnavailableError,
    RateLimitedError,
)
from src.modules.ai.providers.contracts import Source, SynthesisInput
from src.modules.ai.synthesis.services import (
    OpenRouterSynthesisProvider,
    build_openrouter_synthesis_prompts,
    configured_synthesis_provider,
)

INPUT = SynthesisInput(
    system_prompt="Answer.",
    user_prompt="¿Qué dice el reporte?",
    context=(
        Source(
            reference="src-1",
            path="reports/daily.md",
            commit="abc123",
            excerpt="El reporte diario.",
        ),
    ),
    language="es",
    token_budget=512,
    operation_id="op-1",
)


class FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, response: FakeResponse):
        self.response = response
        self.calls: list[dict] = []

    async def post(self, url, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return self.response


def _client(answer: dict, status_code: int = 200) -> FakeClient:
    return FakeClient(
        FakeResponse(
            status_code,
            {"choices": [{"message": {"content": json.dumps(answer)}}]},
        )
    )


def test_the_prompt_keeps_the_language_and_the_provenance():
    system_prompt, user_prompt = build_openrouter_synthesis_prompts(INPUT)

    assert "Answer in the language 'es'." in system_prompt
    assert "JSON object" in system_prompt
    assert "src-1" in user_prompt
    assert "reports/daily.md" in user_prompt
    assert "abc123" in user_prompt


@pytest.mark.asyncio
async def test_generates_with_the_configured_model_and_valid_citations():
    client = _client({"answer": "Las ventas subieron 5%.", "citations": ["src-1"]})
    provider = OpenRouterSynthesisProvider(
        model="vendor/chat", api_key="key", client=client
    )

    result = await provider.generate(INPUT)

    assert result.text == "Las ventas subieron 5%."
    assert result.citations == ("src-1",)
    assert result.model == "vendor/chat"
    assert result.language == "es"
    call = client.calls[0]
    assert call["url"].endswith("/chat/completions")
    assert call["json"]["model"] == "vendor/chat"
    assert call["json"]["response_format"]["type"] == "json_schema"
    assert call["json"]["messages"][0]["role"] == "system"


@pytest.mark.asyncio
async def test_rejects_a_citation_outside_the_allowed_context():
    provider = OpenRouterSynthesisProvider(
        model="vendor/chat",
        api_key="key",
        client=_client({"answer": "Inventado.", "citations": ["inventado"]}),
    )

    with pytest.raises(InvalidProviderOutputError):
        await provider.generate(INPUT)


@pytest.mark.asyncio
async def test_rejects_a_response_without_json():
    client = FakeClient(
        FakeResponse(200, {"choices": [{"message": {"content": "texto libre"}}]})
    )
    provider = OpenRouterSynthesisProvider(
        model="vendor/chat", api_key="key", client=client
    )

    with pytest.raises(InvalidProviderOutputError):
        await provider.generate(INPUT)


@pytest.mark.asyncio
async def test_without_a_configured_model_it_never_falls_back():
    provider = OpenRouterSynthesisProvider(model="", api_key="key")

    assert provider.available is False
    with pytest.raises(ProviderUnavailableError):
        await provider.generate(INPUT)


@pytest.mark.asyncio
async def test_a_rate_limited_response_is_reported_explicitly():
    provider = OpenRouterSynthesisProvider(
        model="vendor/chat", api_key="key", client=_client({}, status_code=429)
    )

    with pytest.raises(RateLimitedError):
        await provider.generate(INPUT)


@pytest.mark.asyncio
async def test_the_configured_provider_uses_the_saved_language_model(monkeypatch):
    from unittest.mock import AsyncMock

    from src.modules.ai.configuration import AIConfigurationService, OpenRouterSettings

    monkeypatch.setattr(
        AIConfigurationService,
        "get_openrouter_settings",
        AsyncMock(
            return_value=(
                OpenRouterSettings(commit_normalizer_model="vendor/chat"),
                None,
            )
        ),
    )

    provider = await configured_synthesis_provider(db=object())

    assert provider.available is True


@pytest.mark.asyncio
async def test_a_missing_language_model_is_reported_explicitly(monkeypatch):
    from unittest.mock import AsyncMock

    from src.modules.ai.configuration import AIConfigurationService, OpenRouterSettings

    monkeypatch.setattr(
        AIConfigurationService,
        "get_openrouter_settings",
        AsyncMock(return_value=(OpenRouterSettings(), None)),
    )

    with pytest.raises(ProviderUnavailableError):
        await configured_synthesis_provider(db=object())


@pytest.mark.asyncio
async def test_trace_records_full_prompts_and_the_consumed_answer(trace_run):
    long_excerpt = "El reporte diario. " + "y" * 800
    input = SynthesisInput(
        system_prompt="Answer.",
        user_prompt="¿Qué dice el reporte?",
        context=(
            Source(
                reference="src-1",
                path="reports/daily.md",
                commit="abc123",
                excerpt=long_excerpt,
            ),
        ),
        language="es",
        token_budget=512,
        operation_id="op-1",
    )
    client = _client(
        {"answer": "Las ventas subieron 5%.", "citations": ["src-1"]}
    )
    provider = OpenRouterSynthesisProvider(
        model="vendor/chat", api_key="secret-key", client=client
    )

    result = await provider.generate(input)

    assert result.text == "Las ventas subieron 5%."
    request = next(
        event for event in trace_run if event["event"] == "synthesis.request"
    )
    assert request["data"]["provider"] == "openrouter"
    assert request["data"]["model"] == "vendor/chat"
    assert "Answer in the language 'es'." in request["data"]["system_prompt"]
    assert "¿Qué dice el reporte?" in request["data"]["user_prompt"]
    assert long_excerpt in request["data"]["user_prompt"]
    assert "src-1" in request["data"]["user_prompt"]
    response = next(
        event for event in trace_run if event["event"] == "synthesis.response"
    )
    assert response["data"]["provider"] == "openrouter"
    assert response["data"]["model"] == "vendor/chat"
    assert response["data"]["text"] == "Las ventas subieron 5%."
    assert response["data"]["citations"] == ["src-1"]
    assert "secret-key" not in json.dumps(trace_run)
    assert "Authorization" not in json.dumps(trace_run)


@pytest.mark.asyncio
async def test_no_trace_events_without_a_bound_context(trace_events):
    provider = OpenRouterSynthesisProvider(
        model="vendor/chat",
        api_key="key",
        client=_client({"answer": "ok", "citations": []}),
    )

    await provider.generate(INPUT)

    assert trace_events == []
