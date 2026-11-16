"""Investigación acotada de `$[find]` antes de una única síntesis.

Una ronda es una ejecución de especialista. La semilla RAG y cada
herramienta propuesta comparten el presupuesto de recuperación; el backend
valida destinos y referencias antes de ejecutar cualquier acción. El planner
JEV planifica, juzga herramientas y verifica suficiencia, pero no concede
permisos ni amplía límites.
"""

from dataclasses import dataclass
from typing import Sequence

from core.lib.debug import emit_test_trace, preview, trace
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors

from ...ai.providers.contracts import (
    RESEARCH_TOOL_LEXICAL_SEARCH,
    RESEARCH_TOOL_READ,
    RESEARCH_TOOL_SEARCH,
    ResearchEvidence,
    ResearchSpecialistInput,
    ResearchSpecialistResult,
    ResearchToolAction,
    ResearchToolReviewInput,
    ResearchVerificationInput,
    ResearchVerificationResult,
)
from ...documents.search.schemas import SearchHit
from ...documents.search.services import document_title
from ..exceptions import ValidationFailedError
from ..search.guided import (
    ResearchPlanInput,
    TERMINATION_BUDGET_EXHAUSTED,
    TERMINATION_CLARIFICATION,
    TERMINATION_COMPLETED,
    TERMINATION_NO_PROGRESS,
    validate_research_tool_action,
)
from ..search.planner import resolve_clarification

TERMINATION_NO_EVIDENCE = "no_evidence"


@dataclass(frozen=True)
class ResearchOperationResult:
    """Evidencia verificada y estado final de la investigación."""

    evidence: tuple[ResearchEvidence, ...]
    findings: tuple[str, ...]
    termination: str
    partial_coverage: bool
    searches_used: int
    rounds_used: int
    clarification: str | None = None
    retrieval: str = "lexical"


class KnowledgeFindResearchService:
    """Ejecuta el ciclo semilla → especialista → jurado → verificación."""

    def __init__(self, *, search, planner, specialist) -> None:
        self._search = search
        self._planner = planner
        self._specialist = specialist

    @handle_service_errors
    async def research(
        self,
        query: str,
        destinations: Sequence,
        *,
        rounds: int,
        retrieval_budget: int,
        db=None,
        locale: str = "",
    ) -> ServiceResult[ResearchOperationResult]:
        instruction = (query or "").strip()
        catalog = tuple(destinations)
        rounds = max(0, int(rounds))
        retrieval_budget = max(0, int(retrieval_budget))

        if not instruction or not catalog or rounds == 0 or retrieval_budget == 0:
            emit_test_trace(
                "research.completed",
                mode="find",
                termination=TERMINATION_BUDGET_EXHAUSTED,
                partial_coverage=False,
                searches_used=0,
                rounds_used=0,
                references=[],
                findings=[],
            )
            return (
                ResearchOperationResult(
                    evidence=(),
                    findings=(),
                    termination=TERMINATION_BUDGET_EXHAUSTED,
                    partial_coverage=False,
                    searches_used=0,
                    rounds_used=0,
                ),
                None,
            )

        trace(
            "find.research.start",
            instruction_chars=len(instruction),
            destination_count=len(catalog),
            rounds=rounds,
            retrieval_budget=retrieval_budget,
        )
        emit_test_trace(
            "research.plan.request",
            mode="find",
            instruction=instruction,
            remaining_budget=rounds,
            remaining_retrieval_budget=retrieval_budget,
            destination_ids=[destination.id for destination in catalog],
            destinations=[
                {
                    "id": destination.id,
                    "scope": destination.scope,
                    "category": destination.category,
                    "area": destination.area,
                    "description": destination.description,
                }
                for destination in catalog
            ],
        )

        plan = await self._planner.plan(
            ResearchPlanInput(
                mode="find",
                instruction=instruction,
                destinations=catalog,
                remaining_budget=rounds,
                remaining_retrieval_budget=retrieval_budget,
                db=db,
            )
        )
        emit_test_trace(
            "research.plan.response",
            actions=[
                {
                    "destination_id": action.destination_id,
                    "query": action.query,
                }
                for action in plan.actions
            ],
            clarification=plan.clarification,
            research_questions=list(plan.research_questions),
        )
        if plan.clarification:
            clarification = resolve_clarification(plan.clarification, locale)
            trace("find.research.clarification", reason=clarification or "")
            emit_test_trace(
                "research.completed",
                mode="find",
                termination=TERMINATION_CLARIFICATION,
                partial_coverage=False,
                searches_used=0,
                rounds_used=0,
                references=[],
                findings=[],
                clarification=clarification,
            )
            return (
                ResearchOperationResult(
                    evidence=(),
                    findings=(),
                    termination=TERMINATION_CLARIFICATION,
                    partial_coverage=False,
                    searches_used=0,
                    rounds_used=0,
                    clarification=clarification,
                ),
                None,
            )

        evidence: dict[str, ResearchEvidence] = {}
        signatures: set[str] = set()
        findings: list[str] = []
        selected_references: set[str] = set()
        retrievals: set[str] = set()
        research_questions = tuple(plan.research_questions)
        searches_used = 0
        rounds_used = 0
        plan_text = instruction

        for action in plan.actions[:1]:
            if searches_used >= retrieval_budget:
                break
            searches_used += 1
            seed = ResearchToolAction(
                tool=RESEARCH_TOOL_SEARCH,
                destination_id=action.destination_id,
                query=action.query,
            )
            ok, reason = validate_research_tool_action(
                seed, destinations=catalog, references=()
            )
            if not ok:
                trace("find.research.seed_rejected", reason=reason)
                emit_test_trace(
                    "research.tool.rejected",
                    tool=seed.tool,
                    destination_id=seed.destination_id,
                    query=seed.query,
                    reason=reason,
                    phase="seed",
                )
                continue
            signature = self._signature(seed)
            if signature in signatures:
                trace("find.research.seed_repeated")
                emit_test_trace(
                    "research.action.repeated",
                    tool=seed.tool,
                    destination_id=seed.destination_id,
                    query=seed.query,
                    phase="seed",
                )
                continue
            signatures.add(signature)
            await self._run_tool(
                seed,
                evidence=evidence,
                destinations=catalog,
                retrievals=retrievals,
                db=db,
            )
            plan_text = f"{action.query} ({action.destination_id})"

        if not evidence:
            trace("find.research.no_evidence")
            emit_test_trace(
                "research.completed",
                mode="find",
                termination=TERMINATION_NO_EVIDENCE,
                partial_coverage=False,
                searches_used=searches_used,
                rounds_used=0,
                references=[],
                findings=[],
            )
            return (
                ResearchOperationResult(
                    evidence=(),
                    findings=(),
                    termination=TERMINATION_NO_EVIDENCE,
                    partial_coverage=False,
                    searches_used=searches_used,
                    rounds_used=0,
                ),
                None,
            )

        termination = TERMINATION_BUDGET_EXHAUSTED
        partial = True
        clarification: str | None = None
        specialist_signatures: set[str] = set()

        while rounds_used < rounds:
            remaining_rounds = rounds - rounds_used
            remaining_budget = retrieval_budget - searches_used
            trace(
                "find.research.specialist",
                round=rounds_used + 1,
                remaining_rounds=remaining_rounds,
                remaining_retrieval_budget=remaining_budget,
                evidence_count=len(evidence),
                references=[item.reference for item in evidence.values()],
                excerpts=[preview(item.excerpt) for item in evidence.values()],
            )
            emit_test_trace(
                "research.specialist.round",
                round=rounds_used + 1,
                remaining_rounds=remaining_rounds,
                remaining_retrieval_budget=remaining_budget,
                plan=plan_text,
                research_questions=list(research_questions),
                evidence=[
                    {
                        "reference": item.reference,
                        "path": item.path,
                        "title": item.title,
                        "excerpt": item.excerpt,
                        "commit": item.commit,
                        "score": item.score,
                    }
                    for item in evidence.values()
                ],
            )
            specialist_result = await self._specialist.run_research_specialist(
                self._specialist_input(
                    instruction=instruction,
                    locale=locale,
                    catalog=catalog,
                    evidence=evidence,
                    plan_text=plan_text,
                    research_questions=research_questions,
                    remaining_rounds=remaining_rounds,
                    remaining_budget=remaining_budget,
                )
            )
            rounds_used += 1
            if not isinstance(specialist_result, ResearchSpecialistResult):
                raise ValidationFailedError(
                    "The research specialist returned an invalid result."
                )
            emit_test_trace(
                "research.specialist.output",
                round=rounds_used,
                findings=specialist_result.findings,
                references=list(specialist_result.references),
                proposed_actions=[
                    {
                        "tool": action.tool,
                        "destination_id": action.destination_id,
                        "query": action.query,
                        "reference": action.reference,
                    }
                    for action in specialist_result.proposed_actions
                ],
            )
            if specialist_result.findings.strip():
                findings.append(specialist_result.findings.strip())
            selected_references.update(
                reference
                for reference in specialist_result.references
                if reference in evidence
            )

            traversed = False
            content_changed = False
            blocked_by_budget = False
            for proposed in specialist_result.proposed_actions:
                if searches_used >= retrieval_budget:
                    blocked_by_budget = True
                    trace(
                        "find.research.budget_blocked",
                        tool=proposed.tool,
                        round=rounds_used,
                    )
                    break
                searches_used += 1
                ok, reason = validate_research_tool_action(
                    proposed,
                    destinations=catalog,
                    references=tuple(evidence),
                )
                if not ok:
                    trace(
                        "find.research.tool_rejected",
                        tool=proposed.tool,
                        reason=reason,
                    )
                    emit_test_trace(
                        "research.tool.rejected",
                        tool=proposed.tool,
                        destination_id=proposed.destination_id,
                        query=proposed.query,
                        reference=proposed.reference,
                        reason=reason,
                        phase="specialist",
                    )
                    continue
                emit_test_trace(
                    "research.tool.validated",
                    tool=proposed.tool,
                    destination_id=proposed.destination_id,
                    query=proposed.query,
                    reference=proposed.reference,
                    remaining_rounds=rounds - rounds_used,
                    remaining_retrieval_budget=retrieval_budget - searches_used,
                )
                signature = self._signature(proposed)
                if signature in signatures:
                    trace(
                        "find.research.tool_repeated",
                        tool=proposed.tool,
                    )
                    emit_test_trace(
                        "research.action.repeated",
                        tool=proposed.tool,
                        destination_id=proposed.destination_id,
                        query=proposed.query,
                        reference=proposed.reference,
                        phase="specialist",
                    )
                    continue
                review = await self._planner.review_tool_action(
                    ResearchToolReviewInput(
                        instruction=instruction,
                        locale=locale,
                        destinations=catalog,
                        action=proposed,
                        evidence=tuple(evidence.values()),
                        remaining_rounds=rounds - rounds_used,
                        remaining_retrieval_budget=(
                            retrieval_budget - searches_used
                        ),
                    ),
                    db=db,
                )
                emit_test_trace(
                    "research.jury.decision",
                    approved=review.approved,
                    reason=review.reason,
                    tool=proposed.tool,
                    destination_id=proposed.destination_id,
                    query=proposed.query,
                    reference=proposed.reference,
                )
                if not review.approved:
                    trace(
                        "find.research.tool_denied",
                        tool=proposed.tool,
                        reason=review.reason,
                    )
                    continue
                signatures.add(signature)
                before = set(evidence)
                changed = await self._run_tool(
                    proposed,
                    evidence=evidence,
                    destinations=catalog,
                    retrievals=retrievals,
                    db=db,
                )
                emit_test_trace(
                    "research.tool.completed",
                    tool=proposed.tool,
                    destination_id=proposed.destination_id,
                    query=proposed.query,
                    reference=proposed.reference,
                    changed=changed,
                    references=list(evidence),
                )
                if set(evidence) - before:
                    traversed = True
                if changed:
                    content_changed = True

            if (
                not specialist_result.findings.strip()
                and not specialist_result.proposed_actions
                and not traversed
                and not content_changed
            ):
                termination = TERMINATION_NO_PROGRESS
                partial = False
                trace("find.research.no_progress", round=rounds_used)
                break

            round_signature = "|".join(
                [
                    specialist_result.findings.strip(),
                    *sorted(
                        self._signature(action)
                        for action in specialist_result.proposed_actions
                    ),
                    *sorted(specialist_result.references),
                ]
            )
            if (
                round_signature in specialist_signatures
                and not traversed
                and not content_changed
            ):
                termination = TERMINATION_NO_PROGRESS
                partial = False
                trace(
                    "find.research.repeated_output",
                    round=rounds_used,
                )
                break
            specialist_signatures.add(round_signature)

            verification = await self._planner.verify(
                ResearchVerificationInput(
                    mode="find",
                    instruction=instruction,
                    locale=locale,
                    destinations=catalog,
                    evidence=tuple(evidence.values()),
                    research_questions=research_questions,
                    remaining_rounds=rounds - rounds_used,
                    remaining_retrieval_budget=retrieval_budget - searches_used,
                ),
                db=db,
            )
            if not isinstance(verification, ResearchVerificationResult):
                raise ValidationFailedError(
                    "The research planner returned an invalid verification."
                )
            trace(
                "find.research.verification",
                status=verification.status,
                reason=verification.reason,
                rounds_used=rounds_used,
                searches_used=searches_used,
            )
            emit_test_trace(
                "research.verification.decision",
                status=verification.status,
                reason=verification.reason,
                rounds_used=rounds_used,
                searches_used=searches_used,
                remaining_rounds=rounds - rounds_used,
                remaining_retrieval_budget=retrieval_budget - searches_used,
            )
            if verification.status == "complete":
                termination = TERMINATION_COMPLETED
                partial = False
                break
            if verification.status == "clarification":
                termination = TERMINATION_CLARIFICATION
                partial = bool(evidence)
                clarification = resolve_clarification(
                    verification.reason, locale
                )
                break
            if verification.status == "no_progress":
                exhausted = (
                    blocked_by_budget
                    or (
                        searches_used >= retrieval_budget
                        and rounds_used < rounds
                    )
                )
                termination = (
                    TERMINATION_BUDGET_EXHAUSTED
                    if exhausted
                    else TERMINATION_NO_PROGRESS
                )
                partial = bool(evidence) and exhausted
                break
            if verification.status != "continue":
                raise ValidationFailedError(
                    "The research planner returned an invalid verification status."
                )
            if rounds_used >= rounds or searches_used >= retrieval_budget:
                termination = TERMINATION_BUDGET_EXHAUSTED
                partial = True
                break
            plan_text = verification.reason or plan_text

        final_evidence = tuple(
            item
            for reference, item in evidence.items()
            if not selected_references or reference in selected_references
        )
        substantive = tuple(
            item
            for item in final_evidence
            if not item.path.endswith("/index.md")
        )
        if substantive:
            final_evidence = substantive
        result = ResearchOperationResult(
            evidence=final_evidence,
            findings=tuple(findings),
            termination=termination,
            partial_coverage=partial,
            searches_used=searches_used,
            rounds_used=rounds_used,
            clarification=clarification,
            retrieval=(
                "semantic" if retrievals == {"semantic"} else "lexical"
            ),
        )
        emit_test_trace(
            "research.completed",
            mode="find",
            termination=result.termination,
            partial_coverage=result.partial_coverage,
            searches_used=result.searches_used,
            rounds_used=result.rounds_used,
            references=[item.reference for item in result.evidence],
            findings=list(result.findings),
            clarification=result.clarification,
            retrieval=result.retrieval,
        )
        return result, None

    def _specialist_input(
        self,
        *,
        instruction: str,
        locale: str,
        catalog: Sequence,
        evidence: dict[str, ResearchEvidence],
        plan_text: str,
        research_questions: tuple[str, ...],
        remaining_rounds: int,
        remaining_budget: int,
    ):
        return ResearchSpecialistInput(
            mode="find",
            instruction=instruction,
            locale=locale,
            destinations=tuple(catalog),
            evidence=tuple(evidence.values()),
            plan=plan_text,
            research_questions=research_questions,
            remaining_rounds=remaining_rounds,
            remaining_retrieval_budget=remaining_budget,
        )

    @staticmethod
    def _signature(action: ResearchToolAction) -> str:
        if action.tool == RESEARCH_TOOL_READ:
            return f"read|{action.reference}"
        return f"{action.tool}|{action.destination_id}|{action.query.strip().casefold()}"

    async def _run_tool(
        self,
        action: ResearchToolAction,
        *,
        evidence: dict[str, ResearchEvidence],
        destinations: Sequence,
        retrievals: set[str] | None = None,
        db,
    ) -> bool:
        """Ejecuta una herramienta ya validada y devuelve si cambió contenido."""
        if action.tool in (
            RESEARCH_TOOL_SEARCH,
            RESEARCH_TOOL_LEXICAL_SEARCH,
        ):
            destination = next(
                (
                    destination
                    for destination in destinations
                    if destination.id == action.destination_id
                ),
                None,
            )
            if destination is None:
                return False
            runner = (
                self._search.search
                if action.tool == RESEARCH_TOOL_SEARCH
                else self._search.lexical_search
            )
            emit_test_trace(
                "retrieval.search.start",
                tool=action.tool,
                destination_id=action.destination_id,
                category=destination.category,
                area=destination.area,
                query=action.query,
            )
            payload, error = await runner(
                action.query,
                area=destination.area,
                category=destination.category,
                db=db,
            )
            if error:
                emit_test_trace(
                    "retrieval.search.failed",
                    tool=action.tool,
                    destination_id=action.destination_id,
                    query=action.query,
                    error_code=getattr(error, "code", ""),
                )
                raise error
            if retrievals is not None:
                retrievals.add(getattr(payload, "retrieval", ""))
            hits = getattr(payload, "hits", payload) or []
            emit_test_trace(
                "retrieval.search.result",
                tool=action.tool,
                destination_id=action.destination_id,
                category=destination.category,
                area=destination.area,
                query=action.query,
                retrieval=getattr(payload, "retrieval", ""),
                hit_count=len(hits),
                references=[hit.reference for hit in hits],
                excerpts=[hit.excerpt for hit in hits],
            )
            before = set(evidence)
            for hit in hits:
                self._add_hit(evidence, hit)
            return set(evidence) != before

        if action.tool == RESEARCH_TOOL_READ:
            current = evidence.get(action.reference)
            if current is None:
                return False
            emit_test_trace(
                "retrieval.read.start",
                reference=action.reference,
                path=current.path,
            )
            try:
                content = self._search.read_content(current.path)
            except Exception:  # noqa: BLE001 — una referencia ausente no rompe la ronda
                trace("find.research.read_failed", reference=action.reference)
                emit_test_trace(
                    "retrieval.read.failed",
                    reference=action.reference,
                    path=current.path,
                )
                return False
            emit_test_trace(
                "retrieval.read.result",
                reference=action.reference,
                path=current.path,
                chars=len(content),
            )
            if current.excerpt == content:
                return False
            evidence[action.reference] = ResearchEvidence(
                reference=current.reference,
                path=current.path,
                title=document_title(content, fallback=current.path),
                excerpt=content,
                commit=current.commit,
                score=current.score,
            )
            return True

        return False

    @staticmethod
    def _add_hit(evidence: dict[str, ResearchEvidence], hit: SearchHit) -> None:
        if hit.reference in evidence:
            return
        evidence[hit.reference] = ResearchEvidence(
            reference=hit.reference,
            path=hit.path,
            title=hit.path,
            excerpt=hit.excerpt,
            commit=hit.commit,
            score=hit.score,
        )
