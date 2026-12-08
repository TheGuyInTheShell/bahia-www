"""Integración de la investigación acotada con la síntesis final."""

import pytest

from src.modules.ai.providers.contracts import (
    ResearchEvidence,
    SynthesisResult,
)
from src.modules.documents.search.schemas import (
    KnowledgeGetResult,
    SearchHit,
)
from src.modules.knowledge.find.research import ResearchOperationResult
from src.modules.knowledge.find.services import KnowledgeFindService


class _SynthesisSpy:
    def __init__(self):
        self.received = None

    async def generate(self, input):
        self.received = input
        return SynthesisResult(
            text="<result>Síntesis</result>",
            citations=tuple(source.reference for source in input.context),
            model="test",
            language=input.language,
        )


class _ResearchSpy:
    def __init__(self, result):
        self._result = result
        self.calls = []

    async def research(
        self,
        query,
        destinations,
        *,
        rounds,
        retrieval_budget,
        db=None,
        locale="",
    ):
        self.calls.append(
            {
                "query": query,
                "destinations": tuple(destinations),
                "rounds": rounds,
                "retrieval_budget": retrieval_budget,
                "db": db,
                "locale": locale,
            }
        )
        return self._result, None


class _GetSpy:
    async def get(self, items, db=None):
        return (
            [
                KnowledgeGetResult(
                    reference=item.reference,
                    status="ok",
                    path="definitions/area/0.md",
                    content="---\ntype: definition\n---\nOriginal source.",
                )
                for item in items
            ],
            None,
        )


def _evidence(index=0):
    return ResearchEvidence(
        reference=f"definitions/area/{index}.md@abc",
        path=f"definitions/area/{index}.md",
        title=f"Documento {index}",
        excerpt=f"Fuente {index}",
        commit="c" * 40,
        score=1 - index / 10,
    )


def _destination(area="sistemas", category="definitions"):
    from src.modules.ai.providers.contracts import AuthorizedDestination

    return AuthorizedDestination(
        id=f"knowledge:{category}:{area}",
        scope="knowledge",
        repo_ref="knowledge",
        workspace_id=None,
        category=category,
        area=area,
        description="answers question about the corpus",
    )


def _catalog(*destinations):
    async def catalog(area, db):
        if area:
            return [d for d in destinations if d.area == area]
        return list(destinations)

    return catalog


def _configuration(**overrides):
    from src.modules.ai.configuration import OpenRouterSettings

    class FakeAIConfiguration:
        async def get_openrouter_settings(self, db=None, cache=None):
            return OpenRouterSettings(**overrides), None

    return FakeAIConfiguration()


def _result(evidence=(), termination="completed", partial=False, clarification=None):
    return ResearchOperationResult(
        evidence=tuple(evidence),
        findings=("Hallazgo",),
        termination=termination,
        partial_coverage=partial,
        searches_used=1,
        rounds_used=1,
        clarification=clarification,
    )


@pytest.mark.asyncio
async def test_find_synthesizes_all_verified_evidence_once():
    evidence = tuple(_evidence(index) for index in range(5))
    research = _ResearchSpy(_result(evidence))
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=research,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=3, search_budget=4),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("question")

    assert error is None
    assert result is not None
    assert synthesis.received is not None
    assert len(synthesis.received.context) == 5
    assert [source.path for source in synthesis.received.context] == [
        f"definitions/area/{index}.md" for index in range(5)
    ]
    assert len(result.sources) == 5
    assert result.synthesis is not None
    assert research.calls[0]["rounds"] == 3
    assert research.calls[0]["retrieval_budget"] == 4
    assert research.calls[0]["query"] == "question"


@pytest.mark.asyncio
async def test_raw_presentation_reads_original_documents_without_calling_synthesis():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=_GetSpy(),
        synthesis_provider=synthesis,
    )
    hit = SearchHit(
        reference="definitions/area/0.md@abc",
        path="definitions/area/0.md",
        commit="c" * 40,
        excerpt="Excerpt",
        score=1.0,
    )

    result, error = await service.present(
        "question",
        [hit],
        output_format="raw",
    )

    assert error is None and result is not None
    assert result[0] is None
    assert result[1][0].content.endswith("Original source.")
    assert synthesis.received is None


@pytest.mark.asyncio
async def test_summary_presentation_uses_summary_instead_of_answer_prompt():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(synthesis_provider=synthesis)
    hit = SearchHit(
        reference="definitions/area/0.md@abc",
        path="definitions/area/0.md",
        commit="c" * 40,
        excerpt="Retrieved evidence",
        score=1.0,
    )

    result, error = await service.present(
        "question",
        [hit],
        output_format="summary",
        synthesis_budget=1,
    )

    assert error is None and result is not None
    assert synthesis.received is not None
    assert "Summarize" in synthesis.received.system_prompt


@pytest.mark.asyncio
async def test_find_uses_the_configured_synthesis_provider(monkeypatch):
    import src.modules.knowledge.find.services as find_module

    synthesis = _SynthesisSpy()

    async def factory(db=None, cache=None):
        return synthesis

    monkeypatch.setattr(find_module, "configured_synthesis_provider", factory)
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result((_evidence(),))),
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("question", db=object())

    assert error is None
    assert result is not None
    assert synthesis.received is not None
    assert synthesis.received.context[0].path == "definitions/area/0.md"


@pytest.mark.asyncio
async def test_find_reports_an_unconfigured_synthesis_model(monkeypatch):
    import src.modules.knowledge.find.services as find_module

    async def factory(db=None, cache=None):
        from src.modules.ai.errors import ProviderUnavailableError

        raise ProviderUnavailableError("The synthesis model is not configured.")

    monkeypatch.setattr(find_module, "configured_synthesis_provider", factory)
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result((_evidence(),))),
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("question", db=object())

    assert result is None
    assert error is not None
    assert error.code == "PROVIDER_UNAVAILABLE"


@pytest.mark.asyncio
async def test_find_returns_no_result_when_no_evidence_exists():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result((), termination="no_evidence")),
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("question")

    assert error is None
    assert result is None
    assert synthesis.received is None


@pytest.mark.asyncio
async def test_find_propagates_clarification_without_synthesis():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=_ResearchSpy(
            _result(termination="clarification", clarification="¿Qué área?")
        ),
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("zzelqvist")

    assert error is None
    assert result is not None
    assert result.clarification == "¿Qué área?"
    assert synthesis.received is None


@pytest.mark.asyncio
async def test_synthesis_budget_zero_skips_synthesis_but_keeps_the_sources():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result((_evidence(),))),
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, synthesis_budget=0),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("answers question")

    assert error is None
    assert synthesis.received is None
    assert result is not None
    assert result.synthesis is None
    assert len(result.sources) == 1


@pytest.mark.asyncio
async def test_find_surfaces_citations_and_partial_coverage():
    evidence = (_evidence(0), _evidence(1))
    research = _ResearchSpy(_result(evidence, partial=True))
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=research,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("answers question")

    assert error is None
    assert result is not None
    assert result.partial_coverage is True
    assert result.synthesis is not None
    assert result.synthesis.citations == (
        "definitions/area/0.md@abc",
        "definitions/area/1.md@abc",
    )


@pytest.mark.asyncio
async def test_find_resolves_the_destination_catalog_through_the_shared_resolver(
    monkeypatch,
):
    calls = []

    async def fake_resolve_destinations(area=None, db=None, catalog=None, fallback=None):
        calls.append((area, db, catalog))
        return [_destination()]

    monkeypatch.setattr(
        "src.modules.knowledge.find.services.resolve_destinations",
        fake_resolve_destinations,
    )
    research = _ResearchSpy(_result((_evidence(),)))
    service = KnowledgeFindService(
        research_service=research,
        synthesis_provider=_SynthesisSpy(),
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("question")

    assert error is None
    assert len(calls) == 1
    assert calls[0][2] is not None
    assert research.calls[0]["destinations"] == tuple([_destination()])

@pytest.mark.asyncio
async def test_synthesis_trace_records_evidence_and_citations(
    debug_messages, monkeypatch
):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result((_evidence(),))),
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    await service.find("answers question")

    joined = "\n".join(debug_messages)
    assert "find.synthesis.request" in joined
    assert "find.synthesis.response" in joined
    assert "definitions/area/0.md@abc" in joined

@pytest.mark.asyncio
async def test_find_prefers_the_query_language_over_a_different_request_locale():
    research = _ResearchSpy(_result((_evidence(),)))
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=research,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find(
        "arquitectura del sistema y convenciones de codigo",
        language="en",
    )

    assert error is None
    assert result is not None
    assert research.calls[0]["locale"] == "es"
    assert synthesis.received is not None
    assert synthesis.received.language == "es"


@pytest.mark.asyncio
async def test_trace_records_the_full_synthesis_context_before_the_model_call(
    trace_run,
):
    evidence = (_evidence(0), _evidence(1))
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result(evidence)),
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    result, error = await service.find("question")

    assert error is None
    assert result is not None
    context_event = next(
        event for event in trace_run if event["event"] == "synthesis.context"
    )
    assert context_event["data"]["instruction"] == "question"
    assert context_event["data"]["partial_coverage"] is False
    assert [
        source["reference"] for source in context_event["data"]["sources"]
    ] == [
        "definitions/area/0.md@abc",
        "definitions/area/1.md@abc",
    ]
    assert context_event["data"]["sources"][0]["excerpt"] == "Fuente 0"
    assert context_event["data"]["sources"][0]["commit"] == "c" * 40


@pytest.mark.asyncio
async def test_no_trace_events_without_a_bound_context(trace_events):
    service = KnowledgeFindService(
        research_service=_ResearchSpy(_result((_evidence(),))),
        synthesis_provider=_SynthesisSpy(),
        configuration_service=_configuration(find_budget=1, search_budget=2),
        catalog=_catalog(*[_destination()]),
    )

    await service.find("question")

    assert trace_events == []
