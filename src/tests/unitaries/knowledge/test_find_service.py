import pytest

from src.modules.ai.providers.contracts import SynthesisResult
from src.modules.documents.search.schemas import KnowledgeSearchResultSet, SearchHit
from src.modules.knowledge.find.services import KnowledgeFindService


class _SearchSpy:
    def __init__(self, hits):
        self.hits = hits
        self.limit = None

    async def search(self, query, *, area=None, limit=10, db=None, category=None):
        self.limit = limit
        return KnowledgeSearchResultSet(hits=self.hits, retrieval="semantic"), None


class _SynthesisSpy:
    def __init__(self):
        self.received = None

    async def generate(self, input):
        self.received = input
        return SynthesisResult(
            text="<result>Summary</result>",
            citations=tuple(source.reference for source in input.context),
            model="test",
            language="en",
        )


def _hit(index):
    return SearchHit(
        reference=f"definitions/area/{index}.md@abc",
        path=f"definitions/area/{index}.md",
        commit="abc",
        excerpt=f"Source {index}",
        score=1 - index / 10,
    )


class _FindSearchSpy:
    def __init__(self, hits):
        self.hits = hits
        self.calls = []

    async def search(self, query, *, area=None, limit=10, db=None, category=None):
        self.calls.append({"query": query, "area": area, "limit": limit, "category": category})
        return KnowledgeSearchResultSet(hits=self.hits, retrieval="semantic"), None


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


def _destinations():
    return [
        _destination("sistemas", "definitions"),
        _destination("sistemas", "workflows"),
        _destination("sistemas", "decisions"),
    ]


@pytest.mark.asyncio
async def test_find_synthesizes_only_the_first_three_search_results():
    hits = [_hit(index) for index in range(5)]
    search = _SearchSpy(hits)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("question")

    assert error is None
    assert result is not None
    # La investigación guiada recupera; el Find limita las fuentes a 3.
    assert len(synthesis.received.context) == 3
    assert [source.path for source in synthesis.received.context] == [
        "definitions/area/0.md",
        "definitions/area/1.md",
        "definitions/area/2.md",
    ]
    assert len(result.sources) == 3


@pytest.mark.asyncio
async def test_find_uses_the_configured_synthesis_provider(monkeypatch):
    import src.modules.knowledge.find.services as find_module

    synthesis = _SynthesisSpy()

    async def factory(db=None, cache=None):
        return synthesis

    monkeypatch.setattr(find_module, "configured_synthesis_provider", factory)
    service = KnowledgeFindService(
        search_service=_SearchSpy([_hit(0)]),
        configuration_service=_configuration(find_budget=1),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("question", db=object())

    assert error is None
    assert result is not None
    assert synthesis.received.context[0].path == "definitions/area/0.md"


@pytest.mark.asyncio
async def test_find_reports_an_unconfigured_synthesis_model(monkeypatch):
    import src.modules.knowledge.find.services as find_module

    async def factory(db=None, cache=None):
        from src.modules.ai.errors import ProviderUnavailableError

        raise ProviderUnavailableError("The synthesis model is not configured.")

    monkeypatch.setattr(find_module, "configured_synthesis_provider", factory)
    service = KnowledgeFindService(
        search_service=_SearchSpy([_hit(0)]),
        configuration_service=_configuration(find_budget=1),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("question", db=object())

    assert result is None
    assert error is not None
    assert error.code == "PROVIDER_UNAVAILABLE"


@pytest.mark.asyncio
async def test_find_returns_no_result_when_no_sources_exist():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=_SearchSpy([]),
        synthesis_provider=synthesis,
        configuration_service=_configuration(),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("question")

    assert error is None
    assert result is None
    assert synthesis.received is None


@pytest.mark.asyncio
async def test_find_scopes_each_guided_search_by_destination_category():
    from src.modules.knowledge.search.guided import ResearchAction, ResearchPlan

    class TwoDestinationPlanner:
        async def plan(self, input):
            if input.memory:
                return ResearchPlan()
            return ResearchPlan(
                actions=tuple(
                    ResearchAction(destination.id, "question")
                    for destination in input.destinations
                    if destination.category in {"definitions", "workflows"}
                )
            )

    search = _FindSearchSpy([_hit(0)])
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=_SynthesisSpy(),
        configuration_service=_configuration(find_budget=2),
        catalog=_catalog(*_destinations()),
        planner=TwoDestinationPlanner(),
    )

    result, error = await service.find("question")

    assert error is None
    assert result is not None
    assert {call["category"] for call in search.calls} == {
        "definitions",
        "workflows",
    }


@pytest.mark.asyncio
async def test_find_spends_the_configured_find_budget():
    hits = [_hit(index) for index in range(4)]
    search = _FindSearchSpy(hits)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=2),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("answers question")

    assert error is None
    assert len(search.calls) == 2
    assert all(call["query"] == "answers question" for call in search.calls)
    assert synthesis.received is not None
    assert result.partial_coverage is True


@pytest.mark.asyncio
async def test_synthesis_is_independent_of_the_research_budget():
    hits = [_hit(index) for index in range(4)]
    search = _FindSearchSpy(hits)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=3, synthesis_budget=1),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("answers question")

    assert error is None
    assert len(search.calls) == 3
    assert synthesis.received is not None
    assert len(synthesis.received.context) == 3
    assert result.synthesis is not None


@pytest.mark.asyncio
async def test_synthesis_budget_zero_skips_synthesis_but_keeps_the_sources():
    hits = [_hit(index) for index in range(4)]
    search = _FindSearchSpy(hits)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=2, synthesis_budget=0),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("answers question")

    assert error is None
    assert len(search.calls) == 2
    assert synthesis.received is None
    assert result is not None
    assert result.synthesis is None
    assert len(result.sources) == 3


@pytest.mark.asyncio
async def test_find_surfaces_the_citations_and_the_partial_coverage_signal():
    hits = [_hit(index) for index in range(2)]
    search = _FindSearchSpy(hits)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("answers question")

    assert error is None
    assert result is not None
    assert result.partial_coverage is True
    assert result.synthesis.citations == (
        "definitions/area/0.md@abc",
        "definitions/area/1.md@abc",
    )


@pytest.mark.asyncio
async def test_find_asks_for_clarification_when_no_destination_matches():
    search = _FindSearchSpy([])
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("zzelqvist")

    assert error is None
    assert search.calls == []
    assert synthesis.received is None
    assert result is not None
    assert result.clarification


@pytest.mark.asyncio
async def test_find_resolves_the_destination_catalog_through_the_shared_resolver(monkeypatch):
    calls = []

    async def fake_resolve_destinations(area=None, db=None, catalog=None, fallback=None):
        calls.append((area, db, catalog))
        return list(_destinations())

    monkeypatch.setattr(
        "src.modules.knowledge.find.services.resolve_destinations",
        fake_resolve_destinations,
    )
    search = _FindSearchSpy([])
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(
        search_service=search,
        synthesis_provider=synthesis,
        configuration_service=_configuration(find_budget=1),
        catalog=_catalog(*_destinations()),
    )

    result, error = await service.find("question")

    assert error is None
    assert len(calls) == 1
    assert calls[0][2] is not None
