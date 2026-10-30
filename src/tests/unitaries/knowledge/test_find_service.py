import pytest

from src.modules.ai.providers.contracts import SynthesisResult
from src.modules.documents.search.schemas import KnowledgeSearchResultSet, SearchHit
from src.modules.knowledge.find.services import KnowledgeFindService


class _SearchSpy:
    def __init__(self, hits):
        self.hits = hits
        self.limit = None

    async def search(self, query, *, area=None, limit=10, db=None):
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


@pytest.mark.asyncio
async def test_find_synthesizes_only_the_first_three_search_results():
    hits = [_hit(index) for index in range(5)]
    search = _SearchSpy(hits)
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(search_service=search, synthesis_provider=synthesis)

    result, error = await service.find("question")

    assert error is None
    assert result is not None
    assert search.limit == 3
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
    service = KnowledgeFindService(search_service=_SearchSpy([_hit(0)]))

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
    service = KnowledgeFindService(search_service=_SearchSpy([_hit(0)]))

    result, error = await service.find("question", db=object())

    assert result is None
    assert error is not None
    assert error.code == "PROVIDER_UNAVAILABLE"


@pytest.mark.asyncio
async def test_find_returns_no_result_when_no_sources_exist():
    synthesis = _SynthesisSpy()
    service = KnowledgeFindService(search_service=_SearchSpy([]), synthesis_provider=synthesis)

    result, error = await service.find("question")

    assert error is None
    assert result is None
    assert synthesis.received is None
