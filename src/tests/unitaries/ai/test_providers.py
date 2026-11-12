"""Adaptadores de proveedor.

El contrato es el mismo para todos: salida validada, máximo tres intentos
totales, error explícito cuando el proveedor no está disponible y ningún
fallback automático.
"""

import math
from io import StringIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from loguru import logger

from src.modules.ai.classifier.services import JevClassifierProvider
from src.modules.ai.classifier.openrouter import (
    OpenRouterClassifierProvider,
    configured_command_provider,
)
from src.modules.ai.configuration import AIConfigurationService
from src.modules.ai.embedding.services import (
    LocalEmbeddingProvider,
    OpenRouterEmbeddingProvider,
    cosine_similarity,
)
from src.modules.ai.errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from src.modules.ai.providers.contracts import (
    AuthorizedDestination,
    ChoiceClassificationInput,
    ClassifierInput,
    EmbeddingInput,
    ResearchEvidence,
    ResearchPlanningInput,
    ResearchToolAction,
    ResearchToolReviewInput,
    ResearchVerificationInput,
    Source,
    SynthesisInput,
    chunk_text,
    detect_language,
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


class TestJevChoiceClassification:
    def _input(self) -> ChoiceClassificationInput:
        return ChoiceClassificationInput(
            instruction="El índice vectorial se guarda en SQLite.",
            choices=("shared", "sistemas"),
            descriptions=(("sistemas", "Decisiones sobre SQLite y vectores."),),
            system_instructions="You classify a document into one area.",
            locale="es",
            operation_id="op-1",
        )

    @pytest.mark.asyncio
    async def test_without_credentials_the_choice_provider_is_unavailable(self):
        provider = JevClassifierProvider(api_key="")

        with pytest.raises(ProviderUnavailableError):
            await provider.classify_choice(self._input())

    def test_a_choice_outside_the_catalog_is_rejected(self):
        provider = JevClassifierProvider(api_key="key")
        response = AsyncMock()
        response.answers = {"choice": AsyncMock(choice="inventada", confidence=0.99)}

        with pytest.raises(InvalidProviderOutputError):
            provider._parse_choice(response, ("shared", "sistemas"))

    def test_confidence_outside_the_range_is_rejected(self):
        provider = JevClassifierProvider(api_key="key")
        response = AsyncMock()
        response.answers = {"choice": AsyncMock(choice="shared", confidence=1.4)}

        with pytest.raises(InvalidProviderOutputError):
            provider._parse_choice(response, ("shared", "sistemas"))

    def test_a_valid_choice_is_parsed(self):
        provider = JevClassifierProvider(api_key="key")
        response = AsyncMock()
        response.answers = {"choice": AsyncMock(choice="sistemas", confidence=0.81)}

        result = provider._parse_choice(response, ("shared", "sistemas"))

        assert result.choice == "sistemas"
        assert result.confidence == 0.81


class TestOpenRouterClassifierProvider:
    def _input(self) -> ClassifierInput:
        return ClassifierInput(
            instruction="encuentra la política de viajes",
            explicit_command=None,
            allowed_actions=("search", "find"),
            locale="es",
            operation_id="op-openrouter",
        )

    def test_classifier_requires_a_model_from_saved_options(self):
        provider = OpenRouterClassifierProvider(api_key="test-key")

        assert provider.available is False

    @pytest.mark.asyncio
    async def test_classifies_and_rejects_actions_outside_the_allowlist(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(message=AsyncMock(content='{"action":"search","confidence":0.91}'))
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        result = await provider.classify(self._input())

        assert result.action == "search"
        assert result.confidence == pytest.approx(0.91)
        call = client.chat.completions.create.call_args.kwargs
        assert call["model"] == "test/classifier"
        assert "search" in call["messages"][1]["content"]

    @pytest.mark.asyncio
    async def test_rejects_invalid_json_and_out_of_allowlist_actions(self):
        for content in ('not json', '{"action":"delete","confidence":1}'):
            client = AsyncMock()
            client.chat.completions.create.return_value.choices = [
                AsyncMock(message=AsyncMock(content=content))
            ]
            provider = OpenRouterClassifierProvider(
                api_key="test-key", model="test/classifier", client=client
            )

            with pytest.raises(InvalidProviderOutputError):
                await provider.classify(self._input())

    @pytest.mark.asyncio
    async def test_requires_credentials(self):
        provider = OpenRouterClassifierProvider(api_key="", model="test/classifier")

        assert provider.available is False
        with pytest.raises(ProviderUnavailableError):
            await provider.classify(self._input())

    @pytest.mark.asyncio
    async def test_translates_timeout_and_rate_limit_errors(self):
        for failure, expected in (
            (TimeoutError("request timed out"), ProviderTimeoutError),
            (RuntimeError("rate limit exceeded"), RateLimitedError),
        ):
            client = AsyncMock()
            client.chat.completions.create.side_effect = failure
            provider = OpenRouterClassifierProvider(
                api_key="test-key", model="test/classifier", client=client
            )

            with pytest.raises(expected):
                await provider.classify(self._input())

    @pytest.mark.asyncio
    async def test_classifies_a_choice_from_the_supplied_catalog(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(message=AsyncMock(content='{"choice":"sistemas","confidence":0.83}'))
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        result = await provider.classify_choice(
            ChoiceClassificationInput(
                instruction="documento",
                choices=("shared", "sistemas"),
                descriptions=(("sistemas", "Índice vectorial y SQLite."),),
                system_instructions="Choose one area.",
            )
        )

        assert result.choice == "sistemas"
        assert result.confidence == pytest.approx(0.83)
        call = client.chat.completions.create.call_args.kwargs
        assert call["response_format"] == {"type": "json_object"}
        assert "sistemas" in call["messages"][1]["content"]

    @pytest.mark.asyncio
    async def test_refines_a_command_through_the_classifier_provider(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(message=AsyncMock(content='{"command":"$[find]\\n<query>prueba</query>"}'))
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        command = await provider.refine(
            "$[find] prueba", "query block missing", locale="es", operation_id="op-test"
        )

        assert command == "$[find]\n<query>prueba</query>"
        call = client.chat.completions.create.call_args.kwargs
        assert call["model"] == "test/classifier"
        assert call["response_format"]["json_schema"]["name"] == "knowledge_command"

    @pytest.mark.asyncio
    async def test_command_provider_logs_missing_classifier_model_without_secrets(
        self, monkeypatch
    ):
        from loguru import logger

        async def settings_without_classifier(self, db=None, cache=None):
            return SimpleNamespace(classifier_model=None, base_url="https://openrouter.ai/api/v1"), None

        monkeypatch.setattr(
            AIConfigurationService, "get_openrouter_settings", settings_without_classifier
        )
        monkeypatch.setattr("core.config.settings.settings.OPENROUTER_API_KEY", "test-key")
        sink = StringIO()
        sink_id = logger.add(sink, level="DEBUG", format="{message}")
        try:
            with pytest.raises(ProviderUnavailableError):
                await configured_command_provider()
        finally:
            logger.remove(sink_id)

        assert "reason=classifier_model_not_selected" in sink.getvalue()
        assert "test-key" not in sink.getvalue()

    @pytest.mark.asyncio
    async def test_rejects_a_choice_outside_the_supplied_catalog(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(message=AsyncMock(content='{"choice":"invented","confidence":0.9}'))
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        with pytest.raises(InvalidProviderOutputError):
            await provider.classify_choice(
                ChoiceClassificationInput(instruction="documento", choices=("shared",))
            )

    def test_configured_classifier_uses_the_openrouter_adapter(self, monkeypatch):
        from core.config.settings import settings
        from src.modules.ai.classifier.openrouter import configured_classifier_provider
        from src.modules.ai.configuration import OpenRouterSettings

        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")

        provider = configured_classifier_provider(
            OpenRouterSettings(classifier_model="test/classifier")
        )

        assert isinstance(provider, OpenRouterClassifierProvider)
        assert provider.available is True


class TestOpenRouterResearchPlanner:
    """Plan estructurado de investigación dentro del catálogo autorizado."""

    def _destination(self) -> AuthorizedDestination:
        return AuthorizedDestination(
            id="knowledge:definitions:sistemas",
            scope="knowledge",
            repo_ref="knowledge",
            workspace_id=None,
            category="definitions",
            area="sistemas",
            description="documentos vectoriales",
        )

    def _input(self) -> ResearchPlanningInput:
        return ResearchPlanningInput(
            mode="search",
            instruction="¿Qué sabemos de los documentos vectoriales?",
            destinations=(self._destination(),),
            remaining_budget=2,
            remaining_retrieval_budget=3,
            locale="es",
        )

    @pytest.mark.asyncio
    async def test_parses_a_valid_research_plan(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(
                message=AsyncMock(
                    content=(
                        '{"actions":[{"destination_id":'
                        '"knowledge:definitions:sistemas","query":"vectoriales"}],'
                        '"clarification":null,'
                        '"research_questions":["vectoriales"]}'
                    )
                )
            )
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        result = await provider.plan_research(self._input())

        assert result.actions[0].destination_id == "knowledge:definitions:sistemas"
        assert result.actions[0].query == "vectoriales"
        assert result.research_questions == ("vectoriales",)
        assert result.clarification is None
        call = client.chat.completions.create.call_args.kwargs
        assert call["model"] == "test/classifier"
        assert call["response_format"]["json_schema"]["name"] == (
            "guided_research_plan"
        )
        payload = call["messages"][1]["content"]
        assert '"remaining_budget": 2' in payload
        assert '"remaining_retrieval_budget": 3' in payload
        assert '"locale": "es"' in payload

    @pytest.mark.asyncio
    async def test_rejects_invalid_json_and_unauthorized_destinations(self):
        for content in (
            "not json",
            '{"actions":[{"destination_id":"knowledge:secret:otra",'
            '"query":"x"}],"clarification":null}',
            '{"actions":[{"destination_id":'
            '"knowledge:definitions:sistemas","query":"  "}],'
            '"clarification":null}',
        ):
            client = AsyncMock()
            client.chat.completions.create.return_value.choices = [
                AsyncMock(message=AsyncMock(content=content))
            ]
            provider = OpenRouterClassifierProvider(
                api_key="test-key", model="test/classifier", client=client
            )

            with pytest.raises(InvalidProviderOutputError):
                await provider.plan_research(self._input())

    @pytest.mark.asyncio
    async def test_requires_credentials(self):
        provider = OpenRouterClassifierProvider(api_key="", model="test/classifier")

        with pytest.raises(ProviderUnavailableError):
            await provider.plan_research(self._input())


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


class TestOpenRouterEmbeddingProvider:
    @pytest.mark.asyncio
    async def test_embeds_batches_and_keeps_model_version_and_chunk_hash(self):
        client = AsyncMock()
        client.embeddings.create.return_value.data = [
            AsyncMock(index=1, embedding=[0.4, 0.5, 0.6]),
            AsyncMock(index=0, embedding=[0.1, 0.2, 0.3]),
        ]
        provider = OpenRouterEmbeddingProvider(
            api_key="test-key", model="baai/bge-m3", model_version="1",
            dimensions=3, client=client,
        )

        vectors = await provider.embed(
            EmbeddingInput(texts=("Knowledge", "workspace"), content_hash="root", model_version="1")
        )

        client.embeddings.create.assert_awaited_once_with(
            model="baai/bge-m3", input=["Knowledge", "workspace"]
        )
        assert [vector.values for vector in vectors] == [
            (0.1, 0.2, 0.3), (0.4, 0.5, 0.6),
        ]
        assert all(vector.dimensions == 3 for vector in vectors)
        assert all(vector.model_id == "baai/bge-m3" for vector in vectors)
        assert vectors[0].chunk_text_hash == text_hash("Knowledge")

    @pytest.mark.asyncio
    async def test_rejects_unexpected_dimension_and_non_finite_values(self):
        for embedding in ([0.1, 0.2], [0.1, float("nan"), 0.3]):
            client = AsyncMock()
            client.embeddings.create.return_value.data = [AsyncMock(embedding=embedding)]
            provider = OpenRouterEmbeddingProvider(
                api_key="test-key", model="baai/bge-m3", model_version="1",
                dimensions=3, client=client,
            )

            vectors = await provider.embed(
                EmbeddingInput(texts=("Knowledge",), content_hash="root", model_version="1")
            )
            with pytest.raises(InvalidProviderOutputError):
                provider.validate(vectors, expected=1)

    @pytest.mark.asyncio
    async def test_requires_credentials(self):
        provider = OpenRouterEmbeddingProvider(api_key="", model="baai/bge-m3")

        assert provider.available is False
        with pytest.raises(ProviderUnavailableError):
            await provider.embed(
                EmbeddingInput(texts=("Knowledge",), content_hash="root", model_version="1")
            )

    @pytest.mark.asyncio
    async def test_translates_timeout_and_rate_limit_errors(self):
        for failure, expected in (
            (TimeoutError("request timed out"), ProviderTimeoutError),
            (RuntimeError("rate limit exceeded"), RateLimitedError),
        ):
            client = AsyncMock()
            client.embeddings.create.side_effect = failure
            provider = OpenRouterEmbeddingProvider(
                api_key="test-key", model="baai/bge-m3", client=client
            )

            with pytest.raises(expected):
                await provider.embed(
                    EmbeddingInput(texts=("Knowledge",), content_hash="root", model_version="1")
                )


class TestOpenRouterResearchJury:
    """Jurado JEV y verificador de evidencia con salida estructurada."""

    def _destination(self) -> AuthorizedDestination:
        return AuthorizedDestination(
            id="knowledge:definitions:sistemas",
            scope="knowledge",
            repo_ref="knowledge",
            workspace_id=None,
            category="definitions",
            area="sistemas",
            description="documentos vectoriales",
        )

    def _review_input(self) -> ResearchToolReviewInput:
        return ResearchToolReviewInput(
            instruction="¿Qué sabemos de los documentos vectoriales?",
            locale="es",
            destinations=(self._destination(),),
            action=ResearchToolAction(
                tool="search",
                destination_id="knowledge:definitions:sistemas",
                query="vectoriales",
            ),
            remaining_rounds=2,
            remaining_retrieval_budget=3,
        )

    def _verification_input(self) -> ResearchVerificationInput:
        return ResearchVerificationInput(
            mode="find",
            instruction="¿Qué sabemos de los documentos vectoriales?",
            locale="es",
            destinations=(self._destination(),),
            evidence=(
                ResearchEvidence(
                    reference="definitions/sistemas/vector.md@abc",
                    path="definitions/sistemas/vector.md",
                    excerpt="Los documentos vectoriales se indexan.",
                ),
            ),
            remaining_rounds=1,
            remaining_retrieval_budget=2,
        )

    @pytest.mark.asyncio
    async def test_reviews_a_tool_action_with_a_structured_decision(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(
                message=AsyncMock(
                    content='{"approved": true, "reason": "authorized search"}'
                )
            )
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        result = await provider.review_research_tool(self._review_input())

        assert result.approved is True
        assert result.reason == "authorized search"
        call = client.chat.completions.create.call_args.kwargs
        assert call["response_format"]["json_schema"]["name"] == (
            "research_tool_review"
        )
        payload = call["messages"][1]["content"]
        assert '"remaining_rounds": 2' in payload
        assert '"remaining_retrieval_budget": 3' in payload

    @pytest.mark.asyncio
    async def test_rejects_invalid_jury_output(self):
        for content in (
            "not json",
            '{"approved": "yes", "reason": "x"}',
            '{"approved": true}',
        ):
            client = AsyncMock()
            client.chat.completions.create.return_value.choices = [
                AsyncMock(message=AsyncMock(content=content))
            ]
            provider = OpenRouterClassifierProvider(
                api_key="test-key", model="test/classifier", client=client
            )

            with pytest.raises(InvalidProviderOutputError):
                await provider.review_research_tool(self._review_input())

    @pytest.mark.asyncio
    async def test_verifies_evidence_with_a_structured_status(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(
                message=AsyncMock(
                    content='{"status": "continue", "reason": "missing detail"}'
                )
            )
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        result = await provider.verify_research(self._verification_input())

        assert result.status == "continue"
        assert result.reason == "missing detail"
        call = client.chat.completions.create.call_args.kwargs
        assert call["response_format"]["json_schema"]["name"] == (
            "research_verification"
        )
        payload = call["messages"][1]["content"]
        assert '"remaining_rounds": 1' in payload
        assert '"remaining_retrieval_budget": 2' in payload
        assert "definitions/sistemas/vector.md@abc" in payload

    @pytest.mark.asyncio
    async def test_rejects_an_unknown_verification_status(self):
        client = AsyncMock()
        client.chat.completions.create.return_value.choices = [
            AsyncMock(
                message=AsyncMock(
                    content='{"status": "thinking", "reason": "x"}'
                )
            )
        ]
        provider = OpenRouterClassifierProvider(
            api_key="test-key", model="test/classifier", client=client
        )

        with pytest.raises(InvalidProviderOutputError):
            await provider.verify_research(self._verification_input())


def test_detects_spanish_in_a_short_architecture_query():
    assert (
        detect_language("arquitectura del sistema y convenciones de codigo")
        == "es"
    )
