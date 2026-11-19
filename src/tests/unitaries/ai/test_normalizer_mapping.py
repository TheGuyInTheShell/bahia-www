import json

import httpx
import pytest

from src.modules.ai.normalizer.mapping import MappingError, resolve_path, validate_path
from src.modules.ai.normalizer.services import (
    CommitNormalizerProbe,
    CommitNormalizerProvider,
    CommitNormalizerService,
)


def mapped_document() -> str:
    return json.dumps(
        {
            "result": {
                "document": {
                    "markdown": (
                        "---\ntype: definition\ntitle: Prueba\n"
                        "description: Documento de prueba.\n---\n\nCuerpo."
                    )
                }
            }
        }
    )


def build_provider(content: str, model: str = "vendor/normalizer"):
    async def handler(request):
        return httpx.Response(
            200,
            json={
                "model": "vendor/routed",
                "choices": [{"message": {"content": content}}],
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model=model,
        client=client,
    )
    return provider, client


def test_resolve_path_reads_nested_objects_and_arrays():
    payload = {"deep1": {"deep2": [{"deep3": "value"}]}}

    assert resolve_path(payload, "deep1.deep2.0.deep3") == "value"


def build_capturing_provider(content: str):
    captured: dict = {}

    async def handler(request):
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "vendor/routed",
                "choices": [{"message": {"content": content}}],
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )
    return provider, client, captured


def test_resolve_path_returns_none_when_a_segment_is_missing():
    assert resolve_path({"a": {"b": 1}}, "a.c") is None
    assert resolve_path({"a": [1]}, "a.2") is None
    assert resolve_path("text", "a") is None


@pytest.mark.parametrize("path", ["", "  ", ".a", "a.", "a..b"])
def test_validate_path_rejects_empty_segments(path):
    with pytest.raises(MappingError):
        validate_path(path)


@pytest.mark.asyncio
async def test_normalizer_reads_the_document_from_the_configured_path():
    provider, client = build_provider(mapped_document())

    result = await provider.normalize(
        "texto del chat", mapping={"document": "result.document.markdown"}
    )

    assert result.startswith("---\ntype: definition")
    assert result.endswith("Cuerpo.")
    await client.aclose()


@pytest.mark.asyncio
async def test_normalizer_rejects_a_mapping_that_does_not_resolve_to_a_string():
    provider, client = build_provider(mapped_document())

    with pytest.raises(Exception) as failure:
        await provider.normalize(
            "texto del chat", mapping={"document": "result.document"}
        )

    assert getattr(failure.value, "code", "") == "INVALID_PROVIDER_OUTPUT"
    await client.aclose()


@pytest.mark.asyncio
async def test_normalizer_allows_the_model_to_nest_the_document_at_the_mapped_path():
    payload = {"result": {"document": {"markdown": "---\ntype: definition\n---\n\nCuerpo."}}}
    provider, client, sent = build_capturing_provider(json.dumps(payload))

    result = await provider.normalize(
        "texto del chat", mapping={"document": "result.document.markdown"}
    )

    assert result.startswith("---\ntype: definition")
    assert sent["response_format"] == {"type": "json_object"}
    assert "`result.document.markdown`" in sent["messages"][0]["content"]
    await client.aclose()


@pytest.mark.asyncio
async def test_normalizer_keeps_the_strict_schema_without_a_mapping():
    provider, client, sent = build_capturing_provider(
        json.dumps({"document": "---\ntype: definition\n\nCuerpo."})
    )

    await provider.normalize("texto del chat")

    assert sent["response_format"]["type"] == "json_schema"
    await client.aclose()


@pytest.mark.asyncio
async def test_normalizer_falls_back_to_the_direct_document_when_the_path_misses():
    provider, client = build_provider(
        json.dumps({"document": "---\ntype: definition\n\nCuerpo."})
    )

    result = await provider.normalize(
        "texto del chat", mapping={"document": "result.document.markdown"}
    )

    assert result.startswith("---\ntype: definition")
    await client.aclose()


@pytest.mark.asyncio
async def test_probe_returns_the_json_payload_and_the_routed_model():
    provider, client = build_provider(mapped_document())

    result = await provider.probe("texto del chat")

    assert result.parsed == json.loads(mapped_document())
    assert result.routed_model == "vendor/routed"
    assert result.content == mapped_document()
    await client.aclose()


@pytest.mark.asyncio
async def test_probe_reports_a_non_json_answer_without_parsing_it():
    provider, client = build_provider("User Safety: safe")

    result = await provider.probe("texto del chat")

    assert result.parsed is None
    assert result.content == "User Safety: safe"
    await client.aclose()


class FakeConfiguration:
    async def get_openrouter_settings(self, db=None, cache=None):
        from src.modules.ai.configuration import OpenRouterSettings

        return OpenRouterSettings(), None


def probe_service(monkeypatch, probe):
    from typing import cast

    from src.modules.ai.configuration import AIConfigurationService

    service = CommitNormalizerService()
    service.AIConfigurationService = cast(
        AIConfigurationService, FakeConfiguration()
    )

    class FakeProvider:
        def __init__(self, **kwargs):
            self.available = True

        async def probe(self, content):
            return probe

    monkeypatch.setattr(
        "src.modules.ai.normalizer.services.CommitNormalizerProvider", FakeProvider
    )
    monkeypatch.setattr("src.modules.ai.normalizer.services.settings.OPENROUTER_API_KEY", "key")
    return service


@pytest.mark.asyncio
async def test_probe_service_reports_a_json_answer(monkeypatch):
    service = probe_service(
        monkeypatch,
        CommitNormalizerProbe(
            content='{"document":"x"}',
            routed_model="vendor/routed",
            latency_ms=12,
            parsed={"document": "x"},
        ),
    )

    result, error = await service.probe("vendor/model", db=object())

    assert error is None
    assert result.status == "json"
    assert result.routed_model == "vendor/routed"
    assert result.payload == {"document": "x"}


@pytest.mark.asyncio
async def test_probe_service_reports_text_without_json(monkeypatch):
    service = probe_service(
        monkeypatch,
        CommitNormalizerProbe(
            content="User Safety: safe",
            routed_model="vendor/routed",
            latency_ms=8,
            parsed=None,
        ),
    )

    result, error = await service.probe("vendor/model", db=object())

    assert error is None
    assert result.status == "not_json"
    assert result.content == "User Safety: safe"
