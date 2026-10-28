import httpx
import pytest

from src.modules.ai.catalog import OpenRouterModelCatalog


MODELS = [
    {
        "id": "vendor/chat-model",
        "name": "Chat model",
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "supported_parameters": ["response_format"],
        "pricing": {"prompt": "0.000003", "completion": "0.000015"},
    },
    {
        "id": "baai/bge-m3",
        "name": "BGE M3",
        "architecture": {"input_modalities": ["text"], "output_modalities": ["embedding"]},
        "supported_parameters": [],
    },
    {
        "id": "typesafe/jev-1.13",
        "name": "TypeSafe: Jev 1.13",
        "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["decisions"]},
        "supported_parameters": [],
    },
]


@pytest.mark.asyncio
async def test_catalog_filters_models_by_the_requested_capability_and_keeps_jev_metadata():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": MODELS})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    catalog = OpenRouterModelCatalog(client=client)

    classifiers = await catalog.list_models("classifier")
    embeddings = await catalog.list_models("embedding")
    jev = await catalog.list_models("jev-decision")

    assert [model.id for model in classifiers.data] == ["vendor/chat-model"]
    assert [model.id for model in embeddings.data] == ["baai/bge-m3"]
    assert jev.data[0].output_modalities == ["decisions"]
    assert jev.data[0].compatible is False
    assert len(requests) == 1
    await client.aclose()


@pytest.mark.asyncio
async def test_catalog_search_is_case_insensitive_and_refresh_reloads_catalog():
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"data": MODELS})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    catalog = OpenRouterModelCatalog(client=client)

    result = await catalog.list_models("classifier", query="VENDOR")
    await catalog.list_models("classifier")
    await catalog.list_models("classifier", refresh=True)

    assert [model.id for model in result.data] == ["vendor/chat-model"]
    assert calls == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_catalog_exposes_prices_per_million_tokens_for_the_selector():
    async def handler(request):
        return httpx.Response(200, json={"data": MODELS})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    catalog = OpenRouterModelCatalog(client=client)

    result = await catalog.list_models("commit-normalizer")

    assert [model.id for model in result.data] == ["vendor/chat-model"]
    assert result.data[0].input_price_per_million == 3.0
    assert result.data[0].output_price_per_million == 15.0
    await client.aclose()


@pytest.mark.asyncio
async def test_catalog_reports_free_models_and_missing_prices_explicitly():
    rows = [
        {
            "id": "free/model",
            "name": "Free model",
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "supported_parameters": ["structured_outputs"],
            "pricing": {"prompt": "0", "completion": "0"},
        },
        {
            "id": "vendor/chat-model",
            "name": "Chat model",
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "supported_parameters": ["response_format"],
        },
        {
            "id": "typesafe/jev-1.13",
            "name": "TypeSafe: Jev 1.13",
            "architecture": {"input_modalities": ["text"], "output_modalities": ["decisions"]},
            "supported_parameters": [],
        },
    ]

    async def handler(request):
        return httpx.Response(200, json={"data": rows})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    catalog = OpenRouterModelCatalog(client=client)

    result = await catalog.list_models("commit-normalizer")

    assert result.data[0].input_price_per_million == 0.0
    assert result.data[0].output_price_per_million == 0.0
    assert result.data[1].input_price_per_million is None
    assert result.data[1].output_price_per_million is None
    await client.aclose()


@pytest.mark.asyncio
async def test_catalog_surfaces_upstream_failures_as_a_typed_error():
    async def handler(request):
        return httpx.Response(429)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    catalog = OpenRouterModelCatalog(client=client)

    result = await catalog.list_models("embedding")

    assert result.data == []
    assert result.error is not None
    await client.aclose()


@pytest.mark.asyncio
async def test_catalog_reads_jev_from_its_endpoints_route_when_missing_from_models_list():
    async def handler(request):
        if request.url.path.endswith("/endpoints"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "typesafe/jev-1.13",
                        "name": "TypeSafe: Jev 1.13",
                        "architecture": {
                            "input_modalities": ["text", "image"],
                            "output_modalities": ["decisions"],
                        },
                        "endpoints": [
                            {"provider_name": "TypeSafe", "supported_parameters": []}
                        ],
                    }
                },
            )
        return httpx.Response(200, json={"data": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    catalog = OpenRouterModelCatalog(client=client)

    result = await catalog.list_models("jev-decision")

    assert len(result.data) == 1
    assert result.data[0].id == "typesafe/jev-1.13"
    assert result.data[0].provider == "TypeSafe"
    assert result.data[0].output_modalities == ["decisions"]
    assert result.data[0].supported_parameters == []
    assert result.data[0].compatible is False
    await client.aclose()
