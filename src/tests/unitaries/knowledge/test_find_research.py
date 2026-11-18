"""Orquestación acotada de la investigación de `$[find]`.

Una ronda es una ejecución de especialista. La semilla RAG y cada
herramienta propuesta comparten el presupuesto de recuperación. El backend
valida destinos y referencias antes de ejecutar cualquier acción.
"""

import pytest

from src.modules.ai.providers.contracts import (
    AuthorizedDestination,
    ResearchEvidence,
    ResearchSpecialistResult,
    ResearchToolAction,
    ResearchToolReviewResult,
    ResearchVerificationResult,
)
from src.modules.documents.search.schemas import KnowledgeSearchResultSet, SearchHit
from src.modules.knowledge.find.research import (
    KnowledgeFindResearchService,
    ResearchOperationResult,
    TERMINATION_BUDGET_EXHAUSTED,
    TERMINATION_CLARIFICATION,
    TERMINATION_COMPLETED,
    TERMINATION_NO_EVIDENCE,
    TERMINATION_NO_PROGRESS,
)
from src.modules.knowledge.search.guided import ResearchAction, ResearchPlan


DESTINATION = AuthorizedDestination(
    id="knowledge:definitions:sistemas",
    scope="knowledge",
    repo_ref="knowledge",
    workspace_id=None,
    category="definitions",
    area="sistemas",
    description="Definiciones de sistemas.",
)
OTHER_DESTINATION = AuthorizedDestination(
    id="knowledge:decisions:sistemas",
    scope="knowledge",
    repo_ref="knowledge",
    workspace_id=None,
    category="decisions",
    area="sistemas",
    description="Decisiones de sistemas.",
)


def _hit(
    reference: str,
    excerpt: str = "Contenido recuperado.",
    score: float = 0.9,
    chunk_id: str = "",
) -> SearchHit:
    path = reference.split("@", 1)[0]
    return SearchHit(
        reference=reference,
        path=path,
        commit="c" * 40,
        excerpt=excerpt,
        score=score,
        chunk_id=chunk_id,
        source_kind="document",
    )


def _commit_hit(reference: str, source_kind: str = "commit_memo") -> SearchHit:
    return SearchHit(
        reference=reference,
        path=reference,
        commit="abc",
        excerpt="Cuerpo del memo.",
        score=0.49,
        source_kind=source_kind,
    )


class FakeSearch:
    def __init__(self, hits_by_query=None, documents=None, floor_hits=None):
        self.calls = []
        self.lexical_calls = []
        self.sweep_calls = []
        self.read_calls = []
        self._hits_by_query = hits_by_query or {}
        self._documents = documents or {}
        self._floor_hits = floor_hits or {}

    async def lexical_sweep(self, query, destinations, *, limit=10, db=None):
        self.sweep_calls.append(query)
        hits = self._floor_hits.get(query, [])
        return KnowledgeSearchResultSet(
            hits=list(hits), retrieval="lexical"
        ), None

    async def search(self, query, *, area=None, limit=10, db=None, category=None):
        self.calls.append(
            {"query": query, "area": area, "category": category, "db": db}
        )
        hits = self._hits_by_query.get(query, [])
        return KnowledgeSearchResultSet(hits=list(hits), retrieval="semantic"), None

    async def lexical_search(
        self, query, *, area=None, limit=10, db=None, category=None
    ):
        self.lexical_calls.append(
            {"query": query, "area": area, "category": category, "db": db}
        )
        hits = self._hits_by_query.get(query, [])
        return KnowledgeSearchResultSet(hits=list(hits), retrieval="lexical"), None

    def read_content(self, path):
        self.read_calls.append(path)
        return self._documents.get(path, "Documento leído completo.")


class FakePlanner:
    def __init__(self, plan=None, reviews=None, verifications=None):
        self._plan = plan or ResearchPlan()
        self._reviews = list(reviews or [])
        self._verifications = list(verifications or [])
        self.plan_inputs = []
        self.review_inputs = []
        self.verification_inputs = []

    async def plan(self, input):
        self.plan_inputs.append(input)
        return self._plan

    async def review_tool_action(self, input, *, db=None):
        self.review_inputs.append(input)
        if not self._reviews:
            return ResearchToolReviewResult(approved=True)
        return self._reviews.pop(0)

    async def verify(self, input, *, db=None):
        self.verification_inputs.append(input)
        if not self._verifications:
            return ResearchVerificationResult(status="complete")
        return self._verifications.pop(0)


class FakeSpecialist:
    def __init__(self, results):
        self._results = list(results)
        self.inputs = []

    async def run_research_specialist(self, input):
        self.inputs.append(input)
        if not self._results:
            return ResearchSpecialistResult(findings="")
        return self._results.pop(0)


def _seed_plan(query="semilla"):
    return ResearchPlan(
        actions=(ResearchAction(DESTINATION.id, query),)
    )


def _service(search, planner, specialist):
    return KnowledgeFindResearchService(
        search=search, planner=planner, specialist=specialist
    )


@pytest.mark.asyncio
async def test_seed_reads_proposed_tool_and_verifies_completion():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(
        hits_by_query={"semilla": [_hit(reference)]},
        documents={"definitions/sistemas/vector.md": "El índice vectorial se reconstruye desde Git."},
    )
    planner = FakePlanner(
        plan=_seed_plan(),
        reviews=[ResearchToolReviewResult(approved=True)],
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="La definición describe el índice.",
                references=(reference,),
                proposed_actions=(
                    ResearchToolAction(
                        tool="search",
                        destination_id=DESTINATION.id,
                        query="indexación",
                    ),
                ),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "¿Cómo se indexa?",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=3,
    )

    assert error is None
    assert isinstance(result, ResearchOperationResult)
    assert result.termination == TERMINATION_COMPLETED
    assert result.partial_coverage is False
    assert result.rounds_used == 1
    assert result.searches_used == 2
    assert {item.reference for item in result.evidence} >= {reference}
    assert specialist.inputs[0].remaining_rounds == 2
    assert specialist.inputs[0].evidence[0].reference == reference
    assert planner.review_inputs[0].action.query == "indexación"
    assert search.calls[0]["query"] == "semilla"
    assert search.calls[1]["query"] == "indexación"


@pytest.mark.asyncio
async def test_read_tool_loads_the_authorized_document_content():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(
        hits_by_query={"semilla": [_hit(reference)]},
        documents={
            "definitions/sistemas/vector.md": (
                "Contenido completo del documento vectorial."
            )
        },
    )
    planner = FakePlanner(
        plan=_seed_plan(),
        reviews=[ResearchToolReviewResult(approved=True)],
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="Leí el documento.",
                proposed_actions=(
                    ResearchToolAction(
                        tool="read",
                        destination_id=DESTINATION.id,
                        reference=reference,
                    ),
                ),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=2,
    )

    assert error is None
    assert search.read_calls == ["definitions/sistemas/vector.md"]
    assert any(
        item.reference == reference
        and item.excerpt == "Contenido completo del documento vectorial."
        for item in result.evidence
    )


@pytest.mark.asyncio
async def test_a_rejected_proposal_does_not_consume_budget():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        reviews=[
            ResearchToolReviewResult(approved=False, reason="redundante"),
            ResearchToolReviewResult(approved=True),
        ],
        verifications=[
            ResearchVerificationResult(status="continue"),
            ResearchVerificationResult(status="complete"),
        ],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="",
                proposed_actions=(
                    ResearchToolAction(
                        tool="search",
                        destination_id=DESTINATION.id,
                        query="otra",
                    ),
                ),
            ),
            ResearchSpecialistResult(
                findings="ok",
                proposed_actions=(
                    ResearchToolAction(
                        tool="search",
                        destination_id=DESTINATION.id,
                        query="distinta",
                    ),
                ),
            ),
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert [call["query"] for call in search.calls] == ["semilla", "distinta"]
    assert result.searches_used == 2


@pytest.mark.asyncio
async def test_a_round_processes_at_most_three_proposals():
    reference = "definitions/sistemas/vector.md@abc"
    hits = {"semilla": [_hit(reference)]}
    hits.update({f"q{n}": [_hit(reference)] for n in range(5)})
    actions = tuple(
        ResearchToolAction(
            tool="search", destination_id=DESTINATION.id, query=f"q{n}"
        )
        for n in range(5)
    )
    search = FakeSearch(hits_by_query=hits)
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [ResearchSpecialistResult(findings="ok", proposed_actions=actions)]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=10,
    )

    assert error is None
    assert len(planner.review_inputs) == 3


@pytest.mark.asyncio
async def test_a_truncated_round_reports_the_discarded_proposals(trace_run):
    reference = "definitions/sistemas/vector.md@abc"
    actions = tuple(
        ResearchToolAction(
            tool="search", destination_id=DESTINATION.id, query=f"q{n}"
        )
        for n in range(5)
    )
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [ResearchSpecialistResult(findings="ok", proposed_actions=actions)]
    )

    await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=10,
    )

    truncated = next(
        event
        for event in trace_run
        if event["event"] == "research.proposals.truncated"
    )
    assert truncated["data"] == {
        "round": 1,
        "total": 5,
        "processed": 3,
        "discarded": 2,
    }


@pytest.mark.asyncio
async def test_a_rejected_seed_does_not_consume_budget():
    search = FakeSearch()
    planner = FakePlanner(
        plan=ResearchPlan(
            actions=(ResearchAction(OTHER_DESTINATION.id, "semilla"),)
        ),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist([])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert result.searches_used == 0
    assert result.termination == TERMINATION_NO_EVIDENCE
    assert search.calls == []


@pytest.mark.asyncio
async def test_no_progress_with_budget_left_continues_instead_of_closing():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[
            ResearchVerificationResult(status="no_progress"),
            ResearchVerificationResult(status="complete"),
        ],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(findings="Sigo sin evidencia nueva."),
            ResearchSpecialistResult(findings="ok", references=(reference,)),
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert len(specialist.inputs) == 2
    assert result.termination == TERMINATION_COMPLETED


@pytest.mark.asyncio
async def test_a_premature_no_progress_reports_the_override(trace_run):
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="no_progress")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="ok")])

    await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    overridden = next(
        event
        for event in trace_run
        if event["event"] == "research.verification.overridden"
    )
    assert overridden["data"]["round"] == 1
    assert overridden["data"]["status"] == "no_progress"
    assert overridden["data"]["remaining_rounds"] == 1
    assert overridden["data"]["remaining_retrieval_budget"] == 1


@pytest.mark.asyncio
async def test_unauthorized_references_are_rejected_without_reading():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="no_progress")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="",
                proposed_actions=(
                    ResearchToolAction(
                        tool="read",
                        destination_id=DESTINATION.id,
                        reference="definitions/sistemas/secreto.md@abc",
                    ),
                ),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=2,
    )

    assert error is None
    assert search.read_calls == []
    assert planner.review_inputs == []
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True


@pytest.mark.asyncio
async def test_duplicate_actions_do_not_repeat_a_search_or_a_read():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        reviews=[
            ResearchToolReviewResult(approved=True),
            ResearchToolReviewResult(approved=True),
        ],
        verifications=[ResearchVerificationResult(status="no_progress")],
    )
    duplicate = ResearchToolAction(
        tool="search",
        destination_id=DESTINATION.id,
        query="repetida",
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="",
                proposed_actions=(duplicate, duplicate),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=3,
    )

    assert error is None
    assert [call["query"] for call in search.calls] == ["semilla", "repetida"]
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True


@pytest.mark.asyncio
async def test_one_specialist_execution_is_one_round_and_continues_until_complete():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[
            ResearchVerificationResult(status="continue", reason="falta detalle"),
            ResearchVerificationResult(status="complete"),
        ],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(findings="Primera ronda."),
            ResearchSpecialistResult(findings="Segunda ronda."),
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert result.termination == TERMINATION_COMPLETED
    assert result.rounds_used == 2
    assert [item.remaining_rounds for item in specialist.inputs] == [2, 1]
    assert [item.remaining_retrieval_budget for item in specialist.inputs] == [1, 1]


@pytest.mark.asyncio
async def test_round_budget_exhaustion_with_evidence_is_partial():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="continue")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="Sigue faltando.")])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=1,
    )

    assert error is None
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True


@pytest.mark.asyncio
async def test_no_seed_evidence_never_runs_a_specialist_or_synthesis():
    search = FakeSearch()
    planner = FakePlanner(plan=_seed_plan())
    specialist = FakeSpecialist([])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert result.termination == TERMINATION_NO_EVIDENCE
    assert specialist.inputs == []
    assert result.evidence == ()


@pytest.mark.asyncio
async def test_empty_specialist_output_terminates_without_an_empty_loop():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(plan=_seed_plan())
    specialist = FakeSpecialist(
        [ResearchSpecialistResult(findings="", references=(), proposed_actions=())]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=3,
        retrieval_budget=3,
    )

    assert error is None
    assert result.termination == TERMINATION_NO_PROGRESS
    assert len(specialist.inputs) == 1


@pytest.mark.asyncio
async def test_planner_clarification_stops_before_searching():
    search = FakeSearch()
    planner = FakePlanner(plan=ResearchPlan(clarification="¿Qué área?"))
    specialist = FakeSpecialist([])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert result.termination == TERMINATION_CLARIFICATION
    assert result.clarification == "¿Qué área?"
    assert search.calls == []


@pytest.mark.asyncio
async def test_a_conclusive_floor_skips_the_semantic_seed_and_ignores_clarification():
    reference = "definitions/tests/documento.md@abc"
    search = FakeSearch(
        floor_hits={"documento de prueba": [_hit(reference, score=1.0)]},
    )
    planner = FakePlanner(
        plan=ResearchPlan(
            actions=(ResearchAction(DESTINATION.id, "documento de prueba"),),
            clarification="¿Qué documentos?",
        )
    )
    specialist = FakeSpecialist(
        [ResearchSpecialistResult(findings="Existe.", references=(reference,))]
    )

    result, error = await _service(search, planner, specialist).research(
        "documento de prueba", (DESTINATION,), rounds=2, retrieval_budget=1
    )

    assert error is None
    assert search.calls == []
    assert search.sweep_calls == ["documento de prueba"]
    assert result.clarification is None
    assert result.searches_used == 0
    assert [item.reference for item in result.evidence] == [reference]


@pytest.mark.asyncio
async def test_a_partial_floor_lets_the_semantic_seed_run():
    partial = "definitions/tests/documento.md@abc"
    search = FakeSearch(
        floor_hits={"documento de prueba": [_hit(partial, score=0.5)]},
        hits_by_query={
            "documento de prueba": [_hit("definitions/tests/real.md@abc")]
        },
    )
    planner = FakePlanner(
        plan=_seed_plan("documento de prueba"),
        verifications=[ResearchVerificationResult(status="complete")],
    )

    result, error = await _service(search, planner, FakeSpecialist([])).research(
        "documento de prueba", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert error is None
    assert [call["query"] for call in search.calls] == ["documento de prueba"]
    assert result.searches_used == 1


@pytest.mark.asyncio
async def test_a_substantive_floor_overrides_a_planner_clarification():
    reference = "definitions/tests/documento.md@abc"
    search = FakeSearch(floor_hits={"documento": [_hit(reference, score=0.5)]})
    planner = FakePlanner(plan=ResearchPlan(clarification="¿Qué documentos?"))
    specialist = FakeSpecialist(
        [ResearchSpecialistResult(findings="Existe.", references=(reference,))]
    )

    result, error = await _service(search, planner, specialist).research(
        "documento", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert error is None
    assert result.clarification is None
    assert [item.reference for item in result.evidence] == [reference]


@pytest.mark.asyncio
async def test_trace_is_silent_when_disabled(debug_messages, monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="ok")])

    await _service(search, planner, specialist).research(
        "consulta", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert debug_messages == []


@pytest.mark.asyncio
async def test_trace_records_the_research_flow_with_bounded_content(
    debug_messages, monkeypatch
):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    monkeypatch.setattr(settings, "DEBUG_TRACE_CHARS", 12)
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(
        hits_by_query={"semilla": [_hit(reference, excerpt="x" * 200)]}
    )
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [ResearchSpecialistResult(findings="hallazgo relevante")]
    )

    await _service(search, planner, specialist).research(
        "consulta", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    joined = "\n".join(debug_messages)
    assert "find.research.start" in joined
    assert "find.research.specialist" in joined
    assert "find.research.verification" in joined
    assert "x" * 12 in joined
    assert "x" * 13 not in joined

@pytest.mark.asyncio
async def test_final_evidence_keeps_every_substantive_document():
    first = "definitions/sistemas/vector.md@abc"
    second = "definitions/sistemas/otro.md@def"
    search = FakeSearch(
        hits_by_query={"semilla": [_hit(first), _hit(second)]},
    )
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="Solo el primero responde.",
                references=(first,),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=2,
    )

    assert error is None
    assert [item.reference for item in result.evidence] == [first, second]

@pytest.mark.asyncio
async def test_repeated_specialist_output_without_new_evidence_stops_the_loop():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[
            ResearchVerificationResult(status="continue"),
            ResearchVerificationResult(status="continue"),
        ],
    )
    repeated = ResearchSpecialistResult(
        findings="La misma conclusion.",
        references=(reference,),
    )
    specialist = FakeSpecialist([repeated, repeated])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=3,
    )

    assert error is None
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True
    assert len(specialist.inputs) == 2


@pytest.mark.asyncio
async def test_repeated_output_with_budget_left_continues_instead_of_closing(
    trace_run,
):
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[
            ResearchVerificationResult(status="continue"),
            ResearchVerificationResult(status="complete"),
        ],
    )
    repeated = ResearchSpecialistResult(
        findings="La misma conclusion.",
        references=(reference,),
    )
    different = ResearchSpecialistResult(
        findings="Nueva conclusion.",
        references=(reference,),
    )
    specialist = FakeSpecialist([repeated, repeated, different])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=3,
        retrieval_budget=3,
    )

    assert error is None
    assert len(specialist.inputs) == 3
    assert result.termination == TERMINATION_COMPLETED
    overridden = next(
        event
        for event in trace_run
        if event["event"] == "research.no_progress.overridden"
    )
    assert overridden["data"]["reason"] == "repeated_output"

@pytest.mark.asyncio
async def test_only_one_seed_action_runs_and_leaves_retrieval_for_the_specialist():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"primera": [_hit(reference)]})
    planner = FakePlanner(
        plan=ResearchPlan(
            actions=(
                ResearchAction(DESTINATION.id, "primera"),
                ResearchAction(DESTINATION.id, "segunda"),
                ResearchAction(DESTINATION.id, "tercera"),
            )
        ),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="ok")])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=3,
        retrieval_budget=3,
    )

    assert error is None
    assert [call["query"] for call in search.calls] == ["primera"]
    assert specialist.inputs[0].remaining_retrieval_budget == 2
    assert result.searches_used == 1


@pytest.mark.asyncio
async def test_the_jury_sees_the_remaining_budget_before_the_action():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="Falta una búsqueda más.",
                proposed_actions=(
                    ResearchToolAction(
                        tool="search",
                        destination_id=DESTINATION.id,
                        query="siguiente",
                    ),
                ),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=2,
    )

    assert error is None
    assert len(planner.review_inputs) == 1
    assert planner.review_inputs[0].remaining_retrieval_budget == 1


@pytest.mark.asyncio
async def test_no_progress_with_exhausted_budget_is_reported_as_partial():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="no_progress")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="Falta contexto.")])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=1,
    )

    assert error is None
    assert result.termination == TERMINATION_BUDGET_EXHAUSTED
    assert result.partial_coverage is True


@pytest.mark.asyncio
async def test_index_pages_do_not_replace_substantive_evidence():
    index = "definitions/sistemas/index.md@idx"
    document = "definitions/sistemas/vector.md@doc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(index), _hit(document)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="El documento sustantivo responde.",
                references=(index, document),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=2,
    )

    assert error is None
    assert [item.reference for item in result.evidence] == [document]


@pytest.mark.parametrize("source_kind", ["commit_memo", "commit_diff"])
@pytest.mark.asyncio
async def test_commit_evidence_never_displaces_a_document(source_kind):
    document = _hit(
        "definitions/tests/documento.md@abc", score=0.9, chunk_id="0"
    )
    commit_hit = _commit_hit(
        "commit:knowledge:knowledge:abc:"
        f"{source_kind.removeprefix('commit_')}",
        source_kind=source_kind,
    )
    search = FakeSearch(hits_by_query={"semilla": [commit_hit, document]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="ok", references=(document.reference,)
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert error is None
    assert [
        item.reference for item in specialist.inputs[0].evidence
    ] == [document.reference]
    assert [item.reference for item in result.evidence] == [document.reference]


@pytest.mark.asyncio
async def test_a_weak_lexical_document_does_not_suppress_commit_evidence():
    document = _hit(
        "definitions/tests/documento.md@abc", score=0.33, chunk_id=""
    )
    memo = _commit_hit("commit:knowledge:knowledge:abc:memo")
    search = FakeSearch(hits_by_query={"semilla": [document, memo]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="El memo describe el cambio.",
                references=(memo.reference,),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "qué cambió", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert error is None
    assert memo.reference in [
        item.reference for item in result.evidence
    ]


@pytest.mark.asyncio
async def test_commit_evidence_is_used_when_there_is_no_document():
    memo = _commit_hit("commit:knowledge:knowledge:abc:memo")
    search = FakeSearch(hits_by_query={"semilla": [memo]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="ok", references=(memo.reference,)
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "qué cambió", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert error is None
    assert result.termination == TERMINATION_COMPLETED
    assert [item.reference for item in result.evidence] == [memo.reference]


@pytest.mark.asyncio
async def test_an_index_page_does_not_block_commit_evidence():
    index = _hit("definitions/tests/index.md@abc", score=1.0)
    memo = _commit_hit("commit:knowledge:knowledge:abc:memo")
    search = FakeSearch(hits_by_query={"semilla": [index, memo]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )

    result, error = await _service(search, planner, FakeSpecialist([])).research(
        "consulta", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert error is None
    assert any(item.reference == memo.reference for item in result.evidence)


@pytest.mark.asyncio
async def test_research_questions_reach_the_specialist_and_the_verifier():
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    questions = ("arquitectura", "convenciones de codigo")
    planner = FakePlanner(
        plan=ResearchPlan(
            actions=(ResearchAction(DESTINATION.id, "semilla"),),
            research_questions=questions,
        ),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="ok")])

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=2,
    )

    assert error is None
    assert specialist.inputs[0].research_questions == questions
    assert planner.verification_inputs[0].research_questions == questions


@pytest.mark.asyncio
async def test_trace_records_seed_specialist_jury_verification_and_completion(
    trace_run,
):
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        reviews=[ResearchToolReviewResult(approved=True, reason="authorized")],
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="La definición describe el índice.",
                references=(reference,),
                proposed_actions=(
                    ResearchToolAction(
                        tool="search",
                        destination_id=DESTINATION.id,
                        query="indexación",
                    ),
                ),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "¿Cómo se indexa?",
        (DESTINATION,),
        rounds=2,
        retrieval_budget=3,
    )

    assert error is None
    assert result is not None
    assert [event["event"] for event in trace_run] == [
        "research.floor.result",
        "research.plan.request",
        "research.plan.response",
        "retrieval.search.start",
        "retrieval.search.result",
        "research.specialist.round",
        "research.specialist.output",
        "research.tool.validated",
        "research.jury.decision",
        "retrieval.search.start",
        "retrieval.search.result",
        "research.tool.completed",
        "research.verification.decision",
        "research.completed",
    ]
    floor = trace_run[0]["data"]
    assert floor["hit_count"] == 0
    assert floor["references"] == []
    assert floor["max_score"] == 0.0
    assert floor["conclusive"] is False
    assert floor["substantive"] is False
    plan_request = trace_run[1]["data"]
    assert plan_request["mode"] == "find"
    assert plan_request["remaining_budget"] == 2
    assert plan_request["remaining_retrieval_budget"] == 3
    seed_start = trace_run[3]["data"]
    assert seed_start["query"] == "semilla"
    assert seed_start["destination_id"] == DESTINATION.id
    assert seed_start["category"] == "definitions"
    seed_result = trace_run[4]["data"]
    assert seed_result["references"] == [reference]
    assert seed_result["excerpts"] == ["Contenido recuperado."]
    round_event = trace_run[5]["data"]
    assert round_event["round"] == 1
    assert round_event["remaining_rounds"] == 2
    assert round_event["evidence"][0]["reference"] == reference
    validated = trace_run[7]["data"]
    assert validated["tool"] == "search"
    assert validated["query"] == "indexación"
    assert validated["destination_id"] == DESTINATION.id
    jury = trace_run[8]["data"]
    assert jury["approved"] is True
    assert jury["reason"] == "authorized"
    assert trace_run[11]["data"]["changed"] is False
    verification = trace_run[12]["data"]
    assert verification["status"] == "complete"
    assert verification["rounds_used"] == 1
    assert verification["searches_used"] == 2
    completed = trace_run[-1]["data"]
    assert completed["termination"] == TERMINATION_COMPLETED
    assert completed["partial_coverage"] is False
    assert completed["rounds_used"] == 1
    assert completed["searches_used"] == 2
    assert completed["references"] == [reference]


@pytest.mark.asyncio
async def test_trace_records_a_rejected_tool_without_calling_the_jury(trace_run):
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="no_progress")],
    )
    specialist = FakeSpecialist(
        [
            ResearchSpecialistResult(
                findings="",
                proposed_actions=(
                    ResearchToolAction(
                        tool="read",
                        destination_id=DESTINATION.id,
                        reference="definitions/sistemas/secreto.md@abc",
                    ),
                ),
            )
        ]
    )

    result, error = await _service(search, planner, specialist).research(
        "consulta",
        (DESTINATION,),
        rounds=1,
        retrieval_budget=2,
    )

    assert error is None
    rejected = next(
        event for event in trace_run if event["event"] == "research.tool.rejected"
    )
    assert rejected["data"]["tool"] == "read"
    assert rejected["data"]["reason"] == "reference_not_authorized"
    assert "research.jury.decision" not in [event["event"] for event in trace_run]
    assert planner.review_inputs == []


@pytest.mark.asyncio
async def test_no_trace_events_without_a_bound_context(trace_events):
    reference = "definitions/sistemas/vector.md@abc"
    search = FakeSearch(hits_by_query={"semilla": [_hit(reference)]})
    planner = FakePlanner(
        plan=_seed_plan(),
        verifications=[ResearchVerificationResult(status="complete")],
    )
    specialist = FakeSpecialist([ResearchSpecialistResult(findings="ok")])

    await _service(search, planner, specialist).research(
        "consulta", (DESTINATION,), rounds=1, retrieval_budget=2
    )

    assert trace_events == []
