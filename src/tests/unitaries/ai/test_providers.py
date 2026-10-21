"""Adaptadores de proveedor.

El contrato es el mismo para todos: salida validada, máximo tres intentos
totales, error explícito cuando el proveedor no está disponible y ningún
fallback automático.
"""

import math
from unittest.mock import AsyncMock

import pytest

from src.modules.ai.classifier.services import JevClassifierProvider
from src.modules.ai.embedding.services import LocalEmbeddingProvider, cosine_similarity
from src.modules.ai.errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from src.modules.ai.providers.contracts import (
    ClassifierInput,
    EmbeddingInput,
    Source,
    SynthesisInput,
    chunk_text,
    text_hash,
)
from src.modules.ai.providers.retry import ProviderFailure, call_with_retries
from src.modules.ai.synthesis.services import GeminiSynthesisProvider, citations_in


class TestRetryPolicy:
    @pytest.mark.asyncio
    async def test_at_most_three_attempts_in_total(self):
        calls = {"count": 0}

        async def always_fails():
            calls["count"] += 1
            raise ProviderTimeoutError("timeout")

        with pytest.raises(ProviderTimeoutError):
            await call_with_retries(always_fails)

        assert calls["count"] == 3

    @pytest.mark.asyncio
    async def test_a_non_retryable_error_is_not_retried(self):
        calls = {"count": 0}

        async def always_fails():
            calls["count"] += 1
            raise InvalidProviderOutputError("salida invalida")

        with pytest.raises(InvalidProviderOutputError):
            await call_with_retries(always_fails)

        assert calls["count"] == 1

    @pytest.mark.asyncio
    async def test_a_retryable_error_recovers(self):
        calls = {"count": 0}

        async def flaky():
            calls["count"] += 1
            if calls["count"] < 2:
                raise ProviderTimeoutError("timeout")
            return "ok"

        assert await call_with_retries(flaky) == "ok"
        assert calls["count"] == 2

    @pytest.mark.asyncio
    async def test_an_explicitly_non_retryable_failure_stops(self):
        calls = {"count": 0}

        async def flaky():
            calls["count"] += 1
            raise ProviderFailure(ProviderTimeoutError("timeout"), retryable=False)

        with pytest.raises(ProviderTimeoutError):
            await call_with_retries(flaky)

        assert calls["count"] == 1


class TestClassifierProvider:
    def _input(self) -> ClassifierInput:
        return ClassifierInput(
            instruction="busca los reports",
            explicit_command=None,
            allowed_actions=("search", "find", "workspace"),
            locale="es",
            operation_id="op-1",
        )

    @pytest.mark.asyncio
    async def test_without_credentials_the_provider_is_unavailable(self):
        provider = JevClassifierProvider(api_key="")

        assert provider.available is False
        with pytest.raises(ProviderUnavailableError):
            await provider.classify(self._input())

    def test_an_action_outside_the_enum_is_rejected(self):
        provider = JevClassifierProvider(api_key="key")
        response = AsyncMock()
        response.answers = {
            "action": AsyncMock(choice="inventar", confidence=0.99)
        }

        with pytest.raises(InvalidProviderOutputError):
            provider._parse(response, ("search", "find"))

    def test_a_missing_answer_is_rejected(self):
        provider = JevClassifierProvider(api_key="key")
        response = AsyncMock()
        response.answers = {}

        with pytest.raises(InvalidProviderOutputError):
            provider._parse(response, ("search", "find"))

    def test_a_valid_answer_is_parsed(self):
        provider = JevClassifierProvider(api_key="key")
        response = AsyncMock()
        response.answers = {
            "action": AsyncMock(choice="search", confidence=0.87)
        }

        result = provider._parse(response, ("search", "find"))

        assert result.action == "search"
        assert result.confidence == 0.87


class TestSynthesisProvider:
    def _input(self, language: str = "es") -> SynthesisInput:
        return SynthesisInput(
            system_prompt="Answer from the context.",
            user_prompt="¿Qué dice el reporte?",
            context=(
                Source(
                    reference="src-1",
                    path="reports/daily.md",
                    commit="abc123",
                    excerpt="El reporte diario.",
                ),
            ),
            language=language,
            token_budget=512,
            operation_id="op-1",
        )

    def test_the_system_prompt_is_english_and_asks_for_the_language(self):
        provider = GeminiSynthesisProvider(api_key="key")
        prompt = provider.build_system_prompt(self._input(language="es"))

        assert "Answer in the language 'es'." in prompt
        assert "You are an assistant" in prompt

    def test_the_context_carries_its_provenance(self):
        provider = GeminiSynthesisProvider(api_key="key")
        prompt = provider.build_user_prompt(self._input())

        assert "src-1" in prompt
        assert "reports/daily.md" in prompt
        assert "abc123" in prompt

    def test_citations_are_read_from_the_result_tags(self):
        assert citations_in("ver <result>src-1, src-2</result>") == ["src-1", "src-2"]

    def test_a_citation_outside_the_context_is_rejected(self):
        provider = GeminiSynthesisProvider(api_key="key")
        response = AsyncMock()
        response.text = "ver <result>inventado</result>"

        with pytest.raises(InvalidProviderOutputError):
            provider._parse(response, self._input())

    def test_a_valid_citation_is_kept(self):
        provider = GeminiSynthesisProvider(api_key="key")
        response = AsyncMock()
        response.text = "ver <result>src-1</result>"

        result = provider._parse(response, self._input())

        assert result.citations == ("src-1",)
        assert result.language == "es"

    @pytest.mark.asyncio
    async def test_without_credentials_the_provider_is_unavailable(self):
        provider = GeminiSynthesisProvider(api_key="")

        assert provider.available is False
        with pytest.raises(ProviderUnavailableError):
            await provider.generate(self._input())


class TestEmbeddingProvider:
    @pytest.mark.asyncio
    async def test_the_dimension_is_constant(self):
        provider = LocalEmbeddingProvider(dimensions=32)
        vectors = await provider.embed(
            EmbeddingInput(
                texts=("uno", "dos", "tres"),
                content_hash="hash",
                model_version="1",
            )
        )

        assert len(vectors) == 3
        assert all(len(vector.values) == 32 for vector in vectors)
        assert all(vector.dimensions == 32 for vector in vectors)

    @pytest.mark.asyncio
    async def test_the_model_and_the_version_travel_with_the_vector(self):
        provider = LocalEmbeddingProvider(model_id="local", model_version="7")
        vector = (
            await provider.embed(
                EmbeddingInput(texts=("uno",), content_hash="hash", model_version="7")
            )
        )[0]

        assert vector.model_id == "local"
        assert vector.model_version == "7"

    @pytest.mark.asyncio
    async def test_the_chunk_hash_is_the_hash_of_the_text(self):
        provider = LocalEmbeddingProvider()
        vector = (
            await provider.embed(
                EmbeddingInput(texts=("uno",), content_hash="hash", model_version="1")
            )
        )[0]

        assert vector.chunk_text_hash == text_hash("uno")

    def test_the_chunking_is_deterministic(self):
        provider = LocalEmbeddingProvider(max_chars=20)
        first = provider.chunk("linea uno\nlinea dos\nlinea tres", "hash")
        second = provider.chunk("linea uno\nlinea dos\nlinea tres", "hash")

        assert first == second
        assert first[0][0] == second[0][0]

    def test_a_different_content_hash_gives_different_chunk_ids(self):
        provider = LocalEmbeddingProvider()
        first = provider.chunk("texto", "hash-a")
        second = provider.chunk("texto", "hash-b")

        assert first[0][0] != second[0][0]

    @pytest.mark.asyncio
    async def test_the_vectors_are_finite(self):
        provider = LocalEmbeddingProvider(dimensions=16)
        vector = (
            await provider.embed(
                EmbeddingInput(texts=("uno",), content_hash="hash", model_version="1")
            )
        )[0]

        assert all(math.isfinite(value) for value in vector.values)

    @pytest.mark.asyncio
    async def test_the_similarity_of_a_text_with_itself_is_one(self):
        provider = LocalEmbeddingProvider(dimensions=32)
        vector = (
            await provider.embed(
                EmbeddingInput(texts=("uno",), content_hash="hash", model_version="1")
            )
        )[0]

        assert cosine_similarity(vector.values, vector.values) == pytest.approx(1.0)

    def test_chunking_respects_the_limit(self):
        chunks = chunk_text("a" * 100, max_chars=30)

        assert all(len(chunk) <= 30 for chunk in chunks)
        assert "".join(chunks) == "a" * 100
