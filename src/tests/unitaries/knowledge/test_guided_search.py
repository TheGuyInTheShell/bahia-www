"""Coordinador reutilizable de investigación para Knowledge.

El coordinador aplica el presupuesto por modo, conserva una memoria efímera y
un conjunto de firmas de acción solo durante la operación, y detiene la
investigación cuando una acción se repite o se agota la cuota. La búsqueda
final consume cuota y cierra el ciclo; no hay recuperación posterior.
"""

import pytest

import src.modules.knowledge.search.planner as planner_module
from src.modules.ai.errors import ProviderUnavailableError
from src.modules.ai.providers.contracts import (
    AuthorizedDestination,
    ResearchPlanningAction,
    ResearchPlanningResult,
    ResearchToolAction,
    ResearchToolReviewInput,
    ResearchToolReviewResult,
    ResearchVerificationInput,
    ResearchVerificationResult,
)
from src.modules.documents.search.schemas import KnowledgeSearchResultSet, SearchHit
from src.modules.knowledge.exceptions import ValidationFailedError
from src.modules.knowledge.search.guided import (
    GuidedResearchService,
    ResearchAction,
    ResearchMemoryEntry,
    ResearchPlan,
    ResearchPlanInput,
    TERMINATION_BUDGET_EXHAUSTED,
    TERMINATION_CLARIFICATION,
    TERMINATION_COMPLETED,
    TERMINATION_REPEATED_ACTION,
    validate_research_tool_action,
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


class FakePlannerProvider:
    """Proveedor estructurado inyectado; nunca habla con la red."""

    def __init__(self, result=None, *, review=None, verification=None):
        self._result = result or ResearchPlanningResult()
        self._review = review
        self._verification = verification
        self.inputs = []
        self.reviews = []
        self.verifications = []

    async def plan_research(self, input):
        self.inputs.append(input)
        return self._result

    async def review_research_tool(self, input):
        self.reviews.append(input)
        return self._review

    async def verify_research(self, input):
        self.verifications.append(input)
        return self._verification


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
    assert [call.remaining_retrieval_budget for call in planner.calls] == [2, 1]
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
    assert result is not None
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
async def test_each_planning_step_receives_remaining_budget_and_retrieved_evidence():
    planner = FakePlanner(
        [
            ResearchPlan(actions=(ResearchAction(DESTINATION.id, "alpha"),)),
            ResearchPlan(actions=(ResearchAction(DESTINATION.id, "beta"),)),
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 2, search=search, planner=planner
    )

    assert error is None
    assert [call.remaining_budget for call in planner.calls] == [2, 1]
    evidence = planner.calls[1].memory
    assert len(evidence) == 1
    assert evidence[0].query == "alpha"
    assert evidence[0].hit_count == 1
    assert evidence[0].references == ("sistemas/1.md@abc",)


@pytest.mark.asyncio
async def test_research_fails_closed_on_unauthorized_destinations():
    planner = FakePlanner(
        [
            ResearchPlan(
                actions=(
                    ResearchAction(DESTINATION.id, "alpha"),
                    ResearchAction("knowledge:secret:otra", "beta"),
                )
            )
        ]
    )
    search = FakeSearch()
    service = GuidedResearchService()

    result, error = await service.research(
        "search", "instrucción", [DESTINATION], 2, search=search, planner=planner
    )

    assert result is None
    assert error is not None
    assert search.calls == []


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
    """Planificación delegada al modelo configurado, sin reglas léxicas."""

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
    async def test_planner_passes_the_catalog_budget_memory_and_language_to_the_model(self):
        provider = FakePlannerProvider(
            ResearchPlanningResult(
                actions=(
                    ResearchPlanningAction(
                        "knowledge:decisions:sistemas", "decisiones de despliegue"
                    ),
                    ResearchPlanningAction(
                        "knowledge:definitions:sistemas", "definición de despliegue"
                    ),
                )
            )
        )
        planner = JevResearchPlanner(provider=provider)

        plan = await planner.plan(
            ResearchPlanInput(
                mode="search",
                instruction="¿Qué sabemos de la arquitectura de despliegue?",
                destinations=(
                    self._destination("decisions"),
                    self._destination("definitions"),
                ),
                remaining_budget=2,
                memory=(
                    ResearchMemoryEntry(
                        signature="knowledge:definitions:sistemas|consulta previa",
                        destination_id="knowledge:definitions:sistemas",
                        query="consulta previa",
                        hit_count=1,
                        references=("definitions/sistemas/doc.md@abc",),
                    ),
                ),
            )
        )

        assert [action.destination_id for action in plan.actions] == [
            "knowledge:decisions:sistemas",
            "knowledge:definitions:sistemas",
        ]
        sent = provider.inputs[0]
        assert sent.mode == "search"
        assert sent.remaining_budget == 2
        assert sent.locale == "es"
        assert [destination.id for destination in sent.destinations] == [
            "knowledge:decisions:sistemas",
            "knowledge:definitions:sistemas",
        ]
        assert sent.memory[0].query == "consulta previa"
        assert sent.memory[0].references == ("definitions/sistemas/doc.md@abc",)

    @pytest.mark.asyncio
    async def test_planner_rejects_destination_ids_outside_the_authorized_catalog(self):
        provider = FakePlannerProvider(
            ResearchPlanningResult(
                actions=(ResearchPlanningAction("knowledge:secret:otra", "alpha"),)
            )
        )
        planner = JevResearchPlanner(provider=provider)

        with pytest.raises(ValidationFailedError):
            await planner.plan(
                ResearchPlanInput(
                    mode="search",
                    instruction="retrieval embeddings",
                    destinations=(self._destination(),),
                    remaining_budget=2,
                )
            )

    @pytest.mark.asyncio
    async def test_planner_rejects_empty_queries(self):
        provider = FakePlannerProvider(
            ResearchPlanningResult(
                actions=(ResearchPlanningAction("knowledge:definitions:sistemas", "  "),)
            )
        )
        planner = JevResearchPlanner(provider=provider)

        with pytest.raises(ValidationFailedError):
            await planner.plan(
                ResearchPlanInput(
                    mode="search",
                    instruction="retrieval embeddings",
                    destinations=(self._destination(),),
                    remaining_budget=2,
                )
            )

    def test_the_planner_prefers_a_search_over_a_clarification(self):
        from src.modules.ai.classifier.openrouter import (
            RESEARCH_PLANNER_SYSTEM_PROMPT,
        )

        assert "short instruction is a keyword" in RESEARCH_PLANNER_SYSTEM_PROMPT

    def test_the_planner_does_not_ask_for_a_category_when_the_area_is_known(self):
        from src.modules.ai.classifier.openrouter import (
            RESEARCH_PLANNER_SYSTEM_PROMPT,
        )

        assert "already declared the area" in RESEARCH_PLANNER_SYSTEM_PROMPT

    @pytest.mark.asyncio
    async def test_planner_does_not_fall_back_to_lexical_selection(
        self, monkeypatch
    ):
        async def unavailable(*args, **kwargs):
            raise ProviderUnavailableError("The classifier model is not configured.")

        monkeypatch.setattr(
            planner_module, "configured_research_planner_provider", unavailable
        )
        planner = JevResearchPlanner()

        with pytest.raises(ProviderUnavailableError):
            await planner.plan(
                ResearchPlanInput(
                    mode="search",
                    instruction="retrieval embeddings",
                    destinations=(self._destination(description="retrieval embeddings"),),
                    remaining_budget=2,
                )
            )


class TestResearchToolContracts:
    """Contratos y validaci�n determinista de herramientas de investigaci�n."""

    def _destinations(self):
        return (_destination("sistemas", "definitions"),)

    def _action(self, **overrides):
        payload = {
            "tool": "search",
            "destination_id": "knowledge:definitions:sistemas",
            "query": "vectoriales",
        }
        payload.update(overrides)
        return ResearchToolAction(**payload)

    def test_accepts_an_authorized_search_with_a_query(self):
        ok, reason = validate_research_tool_action(
            self._action(),
            destinations=self._destinations(),
            references=(),
        )

        assert (ok, reason) == (True, "")

    def test_accepts_lexical_search_inside_the_authorized_destination(self):
        ok, reason = validate_research_tool_action(
            self._action(tool="lexical_search"),
            destinations=self._destinations(),
            references=(),
        )

        assert (ok, reason) == (True, "")

    def test_rejects_unknown_tools_and_empty_queries(self):
        destinations = self._destinations()

        assert validate_research_tool_action(
            self._action(tool="shell"), destinations=destinations, references=()
        )[0] is False
        assert validate_research_tool_action(
            self._action(query="  "), destinations=destinations, references=()
        )[0] is False

    def test_rejects_destinations_outside_the_authorized_catalog(self):
        ok, reason = validate_research_tool_action(
            self._action(destination_id="knowledge:secret:otra"),
            destinations=self._destinations(),
            references=(),
        )

        assert (ok, reason) == (False, "destination_not_authorized")

    def test_read_requires_a_previously_retrieved_reference(self):
        reference = "definitions/sistemas/vector.md@abc"

        missing = validate_research_tool_action(
            self._action(tool="read", query="", reference=""),
            destinations=self._destinations(),
            references=(reference,),
        )
        unauthorized = validate_research_tool_action(
            self._action(
                tool="read",
                query="",
                reference="definitions/sistemas/otro.md@abc",
            ),
            destinations=self._destinations(),
            references=(reference,),
        )
        accepted = validate_research_tool_action(
            self._action(tool="read", query="", reference=reference),
            destinations=self._destinations(),
            references=(reference,),
        )

        assert missing == (False, "reference_required")
        assert unauthorized == (False, "reference_not_authorized")
        assert accepted == (True, "")

    def test_read_rejects_a_commit_record_reference(self):
        commit = "commit:knowledge:knowledge:abc:memo"

        rejected = validate_research_tool_action(
            self._action(tool="read", query="", reference=commit),
            destinations=self._destinations(),
            references=(commit,),
        )

        assert rejected == (False, "Commit records cannot be read as documents.")

    def test_search_requires_a_destination_and_read_requires_a_reference(self):
        destinations = self._destinations()

        assert validate_research_tool_action(
            self._action(destination_id=""),
            destinations=destinations,
            references=(),
        ) == (False, "destination_required")
        assert validate_research_tool_action(
            self._action(tool="read", query="", reference=""),
            destinations=destinations,
            references=(),
        ) == (False, "reference_required")

class TestJevResearchJury:
    """El planner delega juicio y verificación al proveedor configurado."""

    @pytest.mark.asyncio
    async def test_review_tool_action_delegates_the_exact_proposal(self):
        provider = FakePlannerProvider(
            review=ResearchToolReviewResult(
                approved=True, reason="authorized"
            )
        )
        planner = JevResearchPlanner(provider=provider)
        request = ResearchToolReviewInput(
            instruction="consulta",
            locale="es",
            destinations=(DESTINATION,),
            action=ResearchToolAction(
                tool="search",
                destination_id=DESTINATION.id,
                query="vectoriales",
            ),
            remaining_rounds=2,
            remaining_retrieval_budget=3,
        )

        result = await planner.review_tool_action(request)

        assert result.approved is True
        assert result.reason == "authorized"
        assert provider.reviews == [request]

    @pytest.mark.asyncio
    async def test_verify_research_delegates_the_accumulated_evidence(self):
        expected = ResearchVerificationResult(
            status="continue", reason="falta detalle"
        )
        provider = FakePlannerProvider(verification=expected)
        planner = JevResearchPlanner(provider=provider)
        request = ResearchVerificationInput(
            mode="find",
            instruction="consulta",
            locale="es",
            destinations=(DESTINATION,),
            remaining_rounds=1,
            remaining_retrieval_budget=2,
        )

        result = await planner.verify(request)

        assert result is expected
        assert provider.verifications == [request]

    @pytest.mark.asyncio
    async def test_review_and_verification_fail_closed_on_invalid_output(self):
        provider = FakePlannerProvider(review=object(), verification=object())
        planner = JevResearchPlanner(provider=provider)

        with pytest.raises(ValidationFailedError):
            await planner.review_tool_action(
                ResearchToolReviewInput(
                    instruction="consulta",
                    locale="es",
                    destinations=(DESTINATION,),
                    action=ResearchToolAction(
                        tool="search",
                        destination_id=DESTINATION.id,
                        query="vectoriales",
                    ),
                )
            )
        with pytest.raises(ValidationFailedError):
            await planner.verify(
                ResearchVerificationInput(
                    mode="find",
                    instruction="consulta",
                    locale="es",
                    destinations=(DESTINATION,),
                )
            )

class TestPlannerSeedBudget:
    @pytest.mark.asyncio
    async def test_find_plan_keeps_only_one_seed_action(self):
        actions = tuple(
            ResearchPlanningAction(DESTINATION.id, f"q{index}")
            for index in range(3)
        )
        provider = FakePlannerProvider(
            ResearchPlanningResult(actions=actions)
        )
        planner = JevResearchPlanner(provider=provider)

        plan = await planner.plan(
            ResearchPlanInput(
                mode="find",
                instruction="consulta",
                destinations=(DESTINATION,),
                remaining_budget=3,
                remaining_retrieval_budget=3,
            )
        )

        assert len(plan.actions) == 1
        assert plan.actions[0].query == "q0"

    @pytest.mark.asyncio
    async def test_search_mode_can_still_propose_multiple_actions(self):
        actions = tuple(
            ResearchPlanningAction(DESTINATION.id, f"q{index}")
            for index in range(3)
        )
        provider = FakePlannerProvider(
            ResearchPlanningResult(actions=actions)
        )
        planner = JevResearchPlanner(provider=provider)

        plan = await planner.plan(
            ResearchPlanInput(
                mode="search",
                instruction="consulta",
                destinations=(DESTINATION,),
                remaining_budget=3,
                remaining_retrieval_budget=3,
            )
        )

        assert len(plan.actions) == 3


@pytest.mark.asyncio
async def test_trace_records_plan_search_and_completion_in_order(trace_run):
    planner = FakePlanner(
        [
            ResearchPlan(
                actions=(ResearchAction(DESTINATION.id, "alpha"),),
                research_questions=("q1",),
            ),
            ResearchPlan(),
        ]
    )
    search = FakeSearch()

    result, error = await GuidedResearchService().research(
        "search",
        "instrucción completa",
        [DESTINATION],
        2,
        search=search,
        planner=planner,
    )

    assert error is None
    assert result is not None
    assert [event["event"] for event in trace_run] == [
        "research.plan.request",
        "research.plan.response",
        "retrieval.search.start",
        "retrieval.search.result",
        "research.plan.request",
        "research.plan.response",
        "research.completed",
    ]
    request = trace_run[0]["data"]
    assert request["mode"] == "search"
    assert request["instruction"] == "instrucción completa"
    assert request["remaining_budget"] == 2
    assert request["destination_ids"] == [DESTINATION.id]
    assert trace_run[1]["data"]["research_questions"] == ["q1"]
    start = trace_run[2]["data"]
    assert start == {
        "destination_id": DESTINATION.id,
        "category": "decisions",
        "area": "sistemas",
        "query": "alpha",
    }
    found = trace_run[3]["data"]
    assert found["query"] == "alpha"
    assert found["hit_count"] == 1
    assert found["references"] == ["sistemas/1.md@abc"]
    assert found["retrieval"] == "semantic"
    completed = trace_run[-1]["data"]
    assert completed["termination"] == TERMINATION_COMPLETED
    assert completed["partial_coverage"] is False
    assert completed["searches_used"] == 1
    assert completed["budget"] == 2


@pytest.mark.asyncio
async def test_trace_records_a_repeated_action_without_searching_it(trace_run):
    planner = FakePlanner(
        [
            ResearchPlan(actions=(ResearchAction(DESTINATION.id, "alpha"),)),
            ResearchPlan(actions=(ResearchAction(DESTINATION.id, "ALPHA!"),)),
        ]
    )
    search = FakeSearch()

    await GuidedResearchService().research(
        "search", "instrucción", [DESTINATION], 3, search=search, planner=planner
    )

    assert [event["event"] for event in trace_run].count(
        "retrieval.search.start"
    ) == 1
    repeated = next(
        event
        for event in trace_run
        if event["event"] == "research.action.repeated"
    )
    assert repeated["data"]["destination_id"] == DESTINATION.id
    assert repeated["data"]["query"] == "ALPHA!"
    assert trace_run[-1]["data"]["termination"] == TERMINATION_REPEATED_ACTION


@pytest.mark.asyncio
async def test_no_trace_events_without_a_bound_context(trace_events):
    planner = FakePlanner(
        [ResearchPlan(actions=(ResearchAction(DESTINATION.id, "alpha"),))]
    )

    await GuidedResearchService().research(
        "search",
        "instrucción",
        [DESTINATION],
        1,
        search=FakeSearch(),
        planner=planner,
    )

    assert trace_events == []
