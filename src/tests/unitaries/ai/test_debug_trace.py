"""Trazas de depuración genéricas.

Se activan con ``DEBUG_TRACE`` y describen el evento, sus campos y la
correlación de la petición. Nunca incluyen credenciales y no cambian el
resultado del flujo que trazan.
"""

import json

import httpx
import pytest

from core.config.settings import settings
from core.lib.debug import (
    bind_correlation,
    current_correlation,
    preview,
    reset_correlation,
    trace,
)
from src.modules.ai.errors import InvalidProviderOutputError
from src.modules.ai.normalizer.services import CommitNormalizerProvider


def build_provider(content: str, *, response: dict | None = None) -> CommitNormalizerProvider:
    async def handler(request):
        return httpx.Response(
            200,
            json=response
            if response is not None
            else {"choices": [{"message": {"content": content}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return CommitNormalizerProvider(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="openrouter/free",
        client=client,
    )


def test_trace_is_silent_when_disabled(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)

    trace("commit.prepare", stage="start")

    assert debug_messages == []


def test_trace_emits_structured_fields_when_enabled(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)

    trace("commit.prepare", stage="start", attempts=2)

    assert len(debug_messages) == 1
    assert "commit.prepare" in debug_messages[0]
    assert '"stage": "start"' in debug_messages[0]
    assert '"attempts": 2' in debug_messages[0]


def test_trace_carries_the_bound_correlation_id(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    assert current_correlation() == ""
    token = bind_correlation("e9cdd59641d5488fbffa2f706f0def0f")
    try:
        trace("commit.prepare", stage="start")
    finally:
        reset_correlation(token)

    assert '"correlation_id": "e9cdd59641d5488fbffa2f706f0def0f"' in debug_messages[0]
    assert current_correlation() == ""


def test_preview_bounds_the_content_it_shows(monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE_CHARS", 4)

    assert preview("abcdefghij") == "abcd…"
    assert preview("abc") == "abc"


@pytest.mark.asyncio
async def test_normalizer_logs_the_selected_model_and_the_finish_reason(
    debug_messages, monkeypatch
):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    document = json.dumps({"document": "---\ntype: note\n---\nCuerpo."})
    provider = build_provider(
        document,
        response={
            "model": "vendor/free-model:free",
            "choices": [
                {"finish_reason": "stop", "message": {"content": document}}
            ],
        },
    )

    await provider.normalize("texto del chat")

    joined = "\n".join(debug_messages)
    assert "normalizer.response" in joined
    assert "vendor/free-model:free" in joined
    assert '"finish_reason": "stop"' in joined
    assert "test-key" not in joined


@pytest.mark.asyncio
async def test_normalizer_logs_the_shape_when_the_document_is_missing(
    debug_messages, monkeypatch
):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    provider = build_provider("---\ntype: note\ntitle: Prueba\n---\nCuerpo.")

    with pytest.raises(InvalidProviderOutputError):
        await provider.normalize("texto del chat")

    joined = "\n".join(debug_messages)
    assert "normalizer.invalid_output" in joined
    assert '"content_type": "string"' in joined
    assert "---\\ntype: note" in joined


@pytest.mark.asyncio
async def test_normalizer_preview_is_bounded_by_the_setting(
    debug_messages, monkeypatch
):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    monkeypatch.setattr(settings, "DEBUG_TRACE_CHARS", 12)
    provider = build_provider("x" * 200)

    with pytest.raises(InvalidProviderOutputError):
        await provider.normalize("texto del chat")

    joined = "\n".join(debug_messages)
    assert "x" * 12 + "…" in joined
    assert "x" * 13 not in joined


@pytest.mark.asyncio
async def test_normalizer_is_silent_when_the_flag_is_off(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    provider = build_provider(json.dumps({"document": "---\ntype: note\n---\nCuerpo."}))

    await provider.normalize("texto del chat")

    assert debug_messages == []


@pytest.mark.asyncio
async def test_synthesis_logs_prompts_and_response_without_credentials(
    debug_messages, monkeypatch
):
    from src.modules.ai.providers.contracts import Source, SynthesisInput
    from src.modules.ai.synthesis.services import OpenRouterSynthesisProvider

    monkeypatch.setattr(settings, "DEBUG_TRACE", True)

    async def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"answer":"Respuesta","citations":["src-1"]}'
                        }
                    }
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenRouterSynthesisProvider(
        model="test/model", api_key="test-key", client=client
    )
    input = SynthesisInput(
        system_prompt="Answer only from context.",
        user_prompt="Pregunta",
        context=(
            Source(
                reference="src-1",
                path="definitions/sistemas/rag.md",
                commit="abc",
                excerpt="Contexto recuperado.",
            ),
        ),
        language="es",
        token_budget=128,
        operation_id="op-1",
    )

    await provider.generate(input)

    joined = "\n".join(debug_messages)
    assert "synthesis.request" in joined
    assert "synthesis.response" in joined
    assert "Contexto recuperado." in joined
    assert "test-key" not in joined
    await client.aclose()
