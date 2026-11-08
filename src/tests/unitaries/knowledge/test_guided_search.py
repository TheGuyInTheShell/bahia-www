"""Coordinador reutilizable de investigación para Knowledge.

El coordinador aplica el presupuesto por modo, conserva una memoria efímera y
un conjunto de firmas de acción solo durante la operación, y detiene la
investigación cuando una acción se repite o se agota la cuota. La búsqueda
final consume cuota y cierra el ciclo; no hay recuperación posterior.
"""

import pytest

from src.modules.ai.providers.contracts import AuthorizedDestination
from src.modules.documents.search.schemas import KnowledgeSearchResultSet, SearchHit
from src.modules.knowledge.search.guided import (
    GuidedResearchService,
    ResearchAction,
    ResearchPlan,
    ResearchPlanInput,
    TERMINATION_BUDGET_EXHAUSTED,
    TERMINATION_CLARIFICATION,
    TERMINATION_COMPLETED,
    TERMINATION_REPEATED_ACTION,
)
from src.modules.knowledge.search.planner import JevResearchPlanner


def _destination(area="sistemas", category="decisions"):
    return AuthorizedDestination(
        id=f"knowledge:{category}:{area}",
        scope="knowledge",
        repo_ref="knowledge",
        workspace_id=None,
        category=category,
        area=area,
        description=f"{category} en {area}.",
    )


def _hit(reference, score=0.9, path=None):
    return SearchHit(
        reference=reference,
        path=path or f"definitions/area/{reference}.md",
        commit="c" * 40,
        excerpt=f"Fragmento {reference}",
        score=score,
        source_kind="document",
    )


class FakeSearch:
    def __init__(self, hits=None):
        self.calls = []
        self._hits = hits

    async def search(self, query, area=None, limit=10, db=None, category=None):
        self.calls.append({"query": query, "area": area, "category": category})
        index = len(self.calls)
        hits = (
            self._hits
            if self._hits is not None
            else [_hit(f"{area}/{index}.md@abc", score=0.9 - index / 10)]
        )
        return KnowledgeSearchResultSet(hits=list(hits), retrieval="semantic"), None


class FakePlanner:
    def __init__(self, plans):
        self._plans = list(plans)
        self.calls = []

    async def plan(self, input):
        self.calls.append(input)
        if not self._plans:
            return ResearchPlan()
        return self._plans.pop(0)


DESTINATION = _destination()


@pytest.mark.asyncio
async def test_research_spends_mode_budget_and_stops_at_last_request():
    planner = FakePlanner(
        [
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "alpha"),)
            ),
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "beta"),)
            ),
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "gamma"),)
            ),
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 2, search=search, planner=planner
    )

    assert error is None
    assert result is not None
    assert result.budget == 2
    assert result.searches_used == 2
    assert len(search.calls) == 2
    assert result.queries == ("alpha", "beta")
    # El ciclo se cierra tras la última solicitud permitida.
    assert len(planner.calls) == 2
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED


@pytest.mark.asyncio
async def test_research_deduplicates_equivalent_actions():
    planner = FakePlanner(
        [
            ResearchPlan(
                actions=(
                    ResearchAction(DESTINATION.id, "Instalar   el SERVIDOR!"),
                )
            ),
            ResearchPlan(
                actions=(
                    ResearchAction(DESTINATION.id, "instalar el servidor"),
                )
            ),
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 3, search=search, planner=planner
    )

    assert error is None
    assert result is not None
    assert search.calls == [
        {"query": "Instalar   el SERVIDOR!", "area": "sistemas", "category": "decisions"}
    ]
    assert result.searches_used == 1
    assert result.termination == TERMINATION_REPEATED_ACTION
    assert result.partial_coverage is True


@pytest.mark.asyncio
async def test_research_scopes_each_destination_search_by_category():
    destinations = [
        _destination(category="decisions"),
        _destination(category="definitions"),
    ]
    planner = FakePlanner(
        [
            ResearchPlan(actions=(ResearchAction("knowledge:decisions:sistemas", "alpha"),)),
            ResearchPlan(actions=(ResearchAction("knowledge:definitions:sistemas", "beta"),)),
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", destinations, 2, search=search, planner=planner
    )

    assert error is None
    assert len(search.calls) == 2
    assert [(call["area"], call["category"]) for call in search.calls] == [
        ("sistemas", "decisions"),
        ("sistemas", "definitions"),
    ]
    assert result.searches_used == 2
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED


@pytest.mark.asyncio
async def test_research_returns_partial_coverage_when_budget_exhausts():
    planner = FakePlanner(
        [
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "alpha"),)
            ),
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "beta"),)
            ),
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "find", "instrucción", [DESTINATION], 1, search=search, planner=planner
    )

    assert error is None
    assert result is not None
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True
    assert len(result.hits) == 1


@pytest.mark.asyncio
async def test_unclear_destination_returns_clarification_without_search():
    planner = FakePlanner([ResearchPlan(clarification="¿Sobre qué área?")])
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "find", "instrucción", [DESTINATION], 3, search=search, planner=planner
    )

    assert error is None
    assert result is not None
    assert search.calls == []
    assert result.searches_used == 0
    assert result.hits == ()
    assert result.clarification == "¿Sobre qué área?"
    assert result.termination == TERMINATION_CLARIFICATION


@pytest.mark.asyncio
async def test_research_stops_when_the_planner_is_satisfied():
    planner = FakePlanner(
        [
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "alpha"),)
            ),
            ResearchPlan(),
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 3, search=search, planner=planner
    )

    assert error is None
    assert result is not None
    assert result.termination == TERMINATION_COMPLETED
    assert result.partial_coverage is False
    assert result.searches_used == 1


@pytest.mark.asyncio
async def test_planner_returning_none_fails_closed_instead_of_reporting_completed():
    planner = FakePlanner([None])
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 2, search=search, planner=planner
    )

    assert result is None
    assert error is not None
    assert search.calls == []


@pytest.mark.asyncio
async def test_planner_returning_an_invalid_plan_fails_closed():
    planner = FakePlanner(["not-a-plan"])
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 2, search=search, planner=planner
    )

    assert result is None
    assert error is not None
    assert search.calls == []


@pytest.mark.asyncio
async def test_zero_budget_never_searches():
    planner = FakePlanner([])
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search:one", "instrucción", [DESTINATION], 0, search=search, planner=planner
    )

    assert error is None
    assert result is not None
    assert search.calls == []
    assert planner.calls == []
    assert result.searches_used == 0
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True


class TestJevResearchPlanner:
    """Selección de destinos sobre el catálogo cerrado."""

    def _destination(
        self, category: str = "definitions", description: str = "retrieval embeddings"
    ):
        return AuthorizedDestination(
            id=f"knowledge:{category}:sistemas",
            scope="knowledge",
            repo_ref="knowledge",
            workspace_id=None,
            category=category,
            area="sistemas",
            description=description,
        )

    @pytest.mark.asyncio
    async def test_planner_requires_the_destination_selection_confidence_threshold(self):
        planner = JevResearchPlanner()
        plan = await planner.plan(
            ResearchPlanInput(
                mode="search",
                instruction="retrieval embeddings governance",
                destinations=(self._destination(description="retrieval embeddings"),),
                remaining_budget=2,
            )
        )

        assert plan.actions == ()
        assert plan.clarification

    @pytest.mark.asyncio
    async def test_planner_selects_destinations_above_the_selection_threshold(self):
        planner = JevResearchPlanner()
        plan = await planner.plan(
            ResearchPlanInput(
                mode="search",
                instruction="retrieval embeddings",
                destinations=(
                    self._destination(category="decisions", description="retrieval embeddings"),
                    self._destination(category="definitions", description="retrieval embeddings"),
                ),
                remaining_budget=2,
            )
        )

        assert [action.destination_id for action in plan.actions] == [
            "knowledge:decisions:sistemas",
            "knowledge:definitions:sistemas",
        ]

    @pytest.mark.asyncio
    async def test_planner_does_not_reuse_the_classifier_confidence_threshold(self, monkeypatch):
        from core.config.settings import settings

        monkeypatch.setattr(settings, "CLASSIFIER_MIN_CONFIDENCE", 0.0)
        planner = JevResearchPlanner()
        plan = await planner.plan(
            ResearchPlanInput(
                mode="search",
                instruction="retrieval embeddings governance",
                destinations=(self._destination(description="retrieval embeddings"),),
                remaining_budget=2,
            )
        )

        assert plan.actions == ()
        assert plan.clarification
