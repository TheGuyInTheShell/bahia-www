import json

import httpx
import pytest

from src.modules.ai.normalizer.services import CommitNormalizerProvider


def document(**overrides) -> str:
    payload = {
        "document": (
            "---\ntype: note\ntitle: Prueba\ndescription: Documento de prueba.\n---\n\nCuerpo."
        )
    }
    payload.update(overrides)
    return json.dumps(payload)


@pytest.mark.asyncio
async def test_normalizer_returns_the_document_from_the_structured_answer():
    async def handler(request):
        assert request.url.path.endswith("/chat/completions")
        body = json.loads(request.content)
        assert body["temperature"] == 0
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": document()}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    result = await provider.normalize("texto del chat")

    assert result.startswith("---\ntype: note")
    assert result.endswith("Cuerpo.")
    await client.aclose()


@pytest.mark.asyncio
async def test_initial_prompt_only_offers_the_types_the_destination_accepts():
    captured = {}

    async def handler(request):
        captured["messages"] = json.loads(request.content)["messages"]
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": document()}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    await provider.normalize(
        "texto del chat",
        allowed_types=("definition", "workflow", "report", "decision", "artifact"),
    )

    system = captured["messages"][0]["content"]
    assert "definition, workflow, report, decision, artifact" in system
    for rejected in ("note", "guide", "recipe", "job"):
        assert rejected not in system
    await client.aclose()


@pytest.mark.asyncio
async def test_repair_prompt_carries_the_original_document_and_the_issues():
    previous = "type: note\ntitle: Prueba\ndescription: Documento de prueba."
    captured = {}

    async def handler(request):
        captured["messages"] = json.loads(request.content)["messages"]
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": document()}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    await provider.normalize(
        "texto del chat",
        previous=previous,
        issues=[{"code": "okf_frontmatter_missing", "expected": "frontmatter delimited by ---"}],
    )

    messages = captured["messages"]
    assert messages[1] == {"role": "user", "content": "texto del chat"}
    assert messages[2] == {"role": "assistant", "content": previous}
    assert "okf_frontmatter_missing" in messages[3]["content"]
    assert "frontmatter delimited by ---" in messages[3]["content"]
    await client.aclose()


@pytest.mark.asyncio
async def test_repair_prompt_names_the_types_the_destination_accepts():
    captured = {}

    async def handler(request):
        captured["messages"] = json.loads(request.content)["messages"]
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": document()}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    await provider.normalize(
        "texto del chat",
        previous="---\ntype: analysis\n---\n",
        issues=[{"code": "okf_type_unknown", "actual": "analysis"}],
        allowed_types=("decision", "report"),
    )

    repair = captured["messages"][3]["content"]
    assert "decision, report" in repair
    assert "Do not change `type`" in repair
    await client.aclose()


@pytest.mark.asyncio
async def test_normalizer_rejects_a_response_without_a_document():
    async def handler(request):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "not json"}}]}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    with pytest.raises(Exception) as failure:
        await provider.normalize("texto")

    assert getattr(failure.value, "code", "") == "INVALID_PROVIDER_OUTPUT"
    await client.aclose()


@pytest.mark.asyncio
async def test_normalizer_reports_rate_limits_and_missing_configuration():
    async def handler(request):
        return httpx.Response(429)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    with pytest.raises(Exception) as failure:
        await provider.normalize("texto")
    assert getattr(failure.value, "code", "") == "RATE_LIMITED"

    unconfigured = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="",
        model="",
    )
    with pytest.raises(Exception) as missing:
        await unconfigured.normalize("texto")
    assert getattr(missing.value, "code", "") == "PROVIDER_UNAVAILABLE"
    await client.aclose()


@pytest.mark.asyncio
async def test_conflict_resolution_returns_the_structured_document():
    captured = {}

    async def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"document": "---\ntype: report\ntitle: X\ndescription: Y\n---\n\nResuelto.\n"}
                            )
                        }
                    }
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    result = await provider.resolve_conflict(
        path="reports/daily.md",
        base="base",
        current="current",
        incoming="incoming",
    )

    assert result.startswith("---\ntype: report")
    body = captured["body"]
    assert body["response_format"]["json_schema"]["name"] == "okf_conflict_resolution"
    prompt = body["messages"][1]["content"]
    assert "Path: reports/daily.md" in prompt
    assert "Base version:\nbase" in prompt
    assert "Current version:\ncurrent" in prompt
    assert "Incoming proposal:\nincoming" in prompt
    await client.aclose()


@pytest.mark.asyncio
async def test_conflict_resolution_rejects_an_empty_answer():
    async def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": json.dumps({"document": ""})}}
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    with pytest.raises(Exception) as failure:
        await provider.resolve_conflict(
            path="reports/daily.md",
            base="base",
            current="current",
            incoming="incoming",
        )

    assert getattr(failure.value, "code", "") == "INVALID_PROVIDER_OUTPUT"
    await client.aclose()

@pytest.mark.asyncio
async def test_trace_records_full_normalizer_prompt_and_document(trace_run):
    async def handler(request):
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": document()}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    await provider.normalize(
        "texto del chat", allowed_types=("decision", "report")
    )

    request = next(
        event
        for event in trace_run
        if event["event"] == "commit.normalizer.provider_request"
    )
    assert request["data"]["provider"] == "openrouter"
    assert request["data"]["model"] == "vendor/normalizer"
    assert "decision, report" in request["data"]["messages"][0]["content"]
    assert request["data"]["messages"][1] == {
        "role": "user",
        "content": "texto del chat",
    }
    assert request["data"]["response_format"]["type"] == "json_schema"
    response = next(
        event
        for event in trace_run
        if event["event"] == "commit.normalizer.provider_response"
    )
    assert response["data"]["content"] == document()
    assert response["data"]["document"].startswith("---\ntype: note")
    assert "test-key" not in json.dumps(trace_run)
    await client.aclose()


@pytest.mark.asyncio
async def test_trace_records_full_perspective_prompt_and_consumed_draft(trace_run):
    from src.modules.knowledge.commit.schemas import AreaChoice

    perspective = {
        "document": "---\ntype: decision\ntitle: Índice\ndescription: Decisión.\n---\n\nCuerpo.",
        "document_type": "decision",
        "category": "decisions",
        "area": "sistemas",
    }

    async def handler(request):
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(perspective)}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="vendor/normalizer",
        client=client,
    )

    draft = await provider.draft_perspective(
        "aporte del chat",
        perspective="Arquitectura",
        destinations=(
            AreaChoice(
                category="decisions",
                area="sistemas",
                description="Decisiones de arquitectura.",
            ),
        ),
        allowed_types=("decision",),
        locale="es",
    )

    assert draft.category == "decisions"
    request = next(
        event
        for event in trace_run
        if event["event"] == "commit.specialist.provider_request"
    )
    system = request["data"]["messages"][0]["content"]
    user = request["data"]["messages"][1]["content"]
    assert request["data"]["model"] == "vendor/normalizer"
    assert request["data"]["perspective"] == "Arquitectura"
    assert "decision" in system
    assert "Perspective: Arquitectura" in user
    assert "decisions/sistemas: Decisiones de arquitectura." in user
    assert "aporte del chat" in user
    response = next(
        event
        for event in trace_run
        if event["event"] == "commit.specialist.provider_response"
    )
    assert response["data"]["document_type"] == "decision"
    assert response["data"]["category"] == "decisions"
    assert response["data"]["area"] == "sistemas"
    await client.aclose()
