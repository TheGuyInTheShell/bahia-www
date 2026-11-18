"""Propuesta, validación y aplicación de una edición.

La propuesta no escribe. La validación exige acuerdo de JEV y LLM. La
aplicación produce un commit o conserva el estado actual.
"""

from pathlib import Path

import pytest

from src.modules.documents.edit.services import EditService
from src.modules.documents.errors import RevisionConflictError
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.proposal.schemas import (
    AGREEMENT_AGREE,
    AGREEMENT_DISAGREE,
    AGREEMENT_UNAVAILABLE,
)
from src.modules.documents.proposal.services import ProposalService
from src.modules.documents.proposal.validation import ValidationService
from src.modules.documents.search.services import (
    DocumentService,
    body_of,
    read_frontmatter,
    stable_reference,
)

VALID_DOCUMENT = """---
type: report
title: Informe diario
description: Resumen de la jornada
---

# Informe diario

Contenido del informe.
"""


@pytest.fixture
def git(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "workspace", repo_id="workspace-1")
    service.ensure_repository()
    return service


@pytest.fixture
def documents(git: GitService) -> DocumentService:
    return DocumentService(git)


def context() -> CommitContext:
    return CommitContext(
        user_id=1,
        user_label="Ana",
        actor_profile_id=10,
        actor_title="Analista",
        session_id=100,
        operation_id="op-1",
    )


class FakeConflictResolver:
    """Resolver determinista para probar la validación del backend."""

    def __init__(self, resolution: str | None) -> None:
        self.resolution = resolution
        self.calls: list[dict] = []

    async def resolve(self, *, path, base, current, incoming):
        self.calls.append(
            {
                "path": path,
                "base": base,
                "current": current,
                "incoming": incoming,
            }
        )
        return self.resolution


class TestReading:
    def test_a_document_is_read_with_its_provenance(self, git, documents):
        git.write_atomic("reports/daily.md", VALID_DOCUMENT)
        git.commit(["reports/daily.md"], "Informe", context())

        summary = documents.read_document("reports/daily.md")

        assert summary.path == "reports/daily.md"
        assert summary.title == "Informe diario"
        assert summary.head_commit
        assert summary.content_hash
        assert summary.category == "reports"

    def test_the_reference_of_a_document_is_stable(self, git, documents):
        git.write_atomic("reports/daily.md", VALID_DOCUMENT)

        first = documents.read_document("reports/daily.md").id
        second = documents.read_document("reports/daily.md").id

        assert first == second
        assert first == stable_reference("reports/daily.md", documents.read_document("reports/daily.md").content_hash)

    def test_the_reference_changes_with_the_content(self, documents):
        first = stable_reference("reports/daily.md", "hash-a")
        second = stable_reference("reports/daily.md", "hash-b")

        assert first != second

    def test_the_index_of_an_area_defines_its_scope(self, git, documents):
        git.write_atomic(
            "reports/shared/index.md",
            "---\ntype: report\ntitle: Compartido\ndescription: Alcance\n---\n\n"
            "Contenido compartido.\n",
        )

        content = documents.read_index("reports/shared")

        assert "Contenido compartido" in content

    def test_an_area_without_index_is_reported(self, git, documents):
        from src.modules.documents.errors import DocumentNotFoundError

        with pytest.raises(DocumentNotFoundError):
            documents.read_index("reports/shared")


class TestSearch:
    def test_the_search_returns_the_provenance(self, git, documents):
        git.write_atomic("reports/daily.md", "El informe menciona el pipeline de datos.\n")
        git.commit(["reports/daily.md"], "Informe", context())

        hits = documents.search_lexical("pipeline")

        assert hits
        assert hits[0].path == "reports/daily.md"
        assert hits[0].commit
        assert hits[0].reference

    def test_a_query_without_matches_returns_nothing(self, git, documents):
        git.write_atomic("reports/daily.md", "Contenido.\n")

        assert documents.search_lexical("palabra-inexistente") == []

    def test_stopwords_do_not_match_the_whole_corpus(self, git, documents):
        git.write_atomic("reports/daily.md", "El resumen diario.\n")
        git.write_atomic("reports/pliego.md", "Documento de prueba del sistema.\n")

        hits = documents.search_lexical("de la")

        assert hits == []

    def test_a_conclusive_match_scores_one_and_outranks_a_partial_one(
        self, git, documents
    ):
        git.write_atomic("reports/pliego.md", "Documento de prueba del sistema.\n")
        git.write_atomic("reports/daily.md", "El informe menciona una prueba aislada.\n")

        hits = documents.search_lexical("documento de prueba")

        assert hits[0].path == "reports/pliego.md"
        assert hits[0].score == 1.0
        assert all(hit.score < 1.0 for hit in hits[1:])

        # Una palabra vacía que el documento no contiene no rebaja la cobertura.
        conclusive = documents.search_lexical("documento para prueba")

        assert conclusive[0].path == "reports/pliego.md"
        assert conclusive[0].score == 1.0

    def test_the_match_ignores_case_and_accents(self, git, documents):
        git.write_atomic("reports/pliego.md", "Documentación de prueba del sistema.\n")

        hits = documents.search_lexical("documentacion de Prueba")

        assert hits and hits[0].path == "reports/pliego.md"
        assert hits[0].score == 1.0

    def test_the_excerpt_centers_on_an_accented_match(self, git, documents):
        prefix = "Relleno inicial. " * 30
        git.write_atomic(
            "reports/pliego.md",
            prefix + "Documentación de prueba del sistema.\n",
        )

        hit = documents.search_lexical("documentacion")[0]

        assert "Documentación de prueba" in hit.excerpt

    def test_numeric_terms_are_content(self, git, documents):
        git.write_atomic("reports/iso.md", "La norma ISO 27001 define el alcance.\n")

        hits = documents.search_lexical("27001")

        assert hits and hits[0].path == "reports/iso.md"
        assert hits[0].score == 1.0

    def test_a_term_present_only_in_the_frontmatter_counts(self, git, documents):
        git.write_atomic(
            "definitions/tests/doc.md",
            "---\ntype: definition\ntitle: Documento de prueba\n"
            "description: x\n---\n\nCuerpo.\n",
        )

        hits = documents.search_lexical("documento de prueba")

        assert hits and hits[0].path == "definitions/tests/doc.md"

    def test_body_of_drops_the_frontmatter(self):
        content = "---\ntype: report\ntitle: Informe\n---\n\nContenido real.\n"
        assert body_of(content).strip() == "Contenido real."

    def test_body_of_keeps_content_without_frontmatter(self):
        assert body_of("Contenido real.\n") == "Contenido real.\n"


class TestProposal:
    def test_the_proposal_carries_the_diff(self, git):
        git.write_atomic("reports/daily.md", "# Informe\n")
        git.commit(["reports/daily.md"], "Informe", context())

        proposal = ProposalService(git).propose(
            "reports/daily.md", "# Informe\ncontenido\n", operation_id="op-2"
        )

        assert "+contenido" in proposal.diff
        assert proposal.base_commit
        assert proposal.operation_id == "op-2"

    def test_the_proposal_does_not_write(self, git):
        git.write_atomic("reports/daily.md", "# Informe\n")
        git.commit(["reports/daily.md"], "Informe", context())
        head = git.head_commit()

        ProposalService(git).propose("reports/daily.md", "# Informe\ncontenido\n")

        assert git.head_commit() == head
        assert git.read("reports/daily.md") == "# Informe\n"


class TestValidation:
    def test_a_valid_document_with_agreement_passes(self, git):
        validation = ValidationService(git)

        result = validation.validate(
            ProposalService(git).propose("reports/daily.md", VALID_DOCUMENT),
            semantic_verdict=AGREEMENT_AGREE,
            model_verdict=AGREEMENT_AGREE,
        )

        assert result.passed is True
        assert result.agreement == AGREEMENT_AGREE

    def test_disagreement_blocks_the_change(self, git):
        validation = ValidationService(git)

        result = validation.validate(
            ProposalService(git).propose("reports/daily.md", VALID_DOCUMENT),
            semantic_verdict=AGREEMENT_AGREE,
            model_verdict=AGREEMENT_DISAGREE,
        )

        assert result.passed is False
        assert result.agreement == AGREEMENT_DISAGREE
        assert "validators_disagree" in result.reason_codes

    def test_an_unavailable_validator_blocks_the_change(self, git):
        validation = ValidationService(git)

        result = validation.validate(
            ProposalService(git).propose("reports/daily.md", VALID_DOCUMENT),
            semantic_verdict=AGREEMENT_AGREE,
            model_verdict=AGREEMENT_UNAVAILABLE,
        )

        assert result.passed is False
        assert "validator_unavailable" in result.reason_codes

    def test_a_document_without_okf_is_rejected(self, git):
        validation = ValidationService(git)

        result = validation.validate(
            ProposalService(git).propose("reports/daily.md", "# Sin frontmatter\n"),
            semantic_verdict=AGREEMENT_AGREE,
            model_verdict=AGREEMENT_AGREE,
        )

        assert result.passed is False
        assert "okf_frontmatter_missing" in result.reason_codes

    def test_a_document_with_an_incomplete_frontmatter_is_rejected(self, git):
        validation = ValidationService(git)

        result = validation.validate(
            ProposalService(git).propose(
                "reports/daily.md", "---\ntype: report\n---\n\nContenido\n"
            ),
            semantic_verdict=AGREEMENT_AGREE,
            model_verdict=AGREEMENT_AGREE,
        )

        assert result.passed is False
        assert any(
            reason.startswith("okf_field_missing") for reason in result.reason_codes
        )


class TestOkfDiagnostics:
    def test_reports_missing_frontmatter_as_a_structured_issue(self, git):
        issues = ValidationService(git).validate_okf_detailed("# Sin frontmatter\n")

        assert [issue.code for issue in issues] == ["okf_frontmatter_missing"]
        assert issues[0].expected == "frontmatter delimited by ---"
        assert issues[0].reason == "okf_frontmatter_missing"

    def test_reports_an_unclosed_frontmatter_as_missing(self, git):
        issues = ValidationService(git).validate_okf_detailed(
            "---\ntype: report\ntitle: A\ndescription: B\n\nCuerpo.\n"
        )

        assert [issue.code for issue in issues] == ["okf_frontmatter_missing"]

    def test_reports_each_missing_required_field_with_its_name(self, git):
        issues = ValidationService(git).validate_okf_detailed(
            "---\ntype: report\n---\n\nContenido\n"
        )

        missing = [issue for issue in issues if issue.code == "okf_field_missing"]
        assert [issue.field for issue in missing] == ["title", "description"]
        assert all(issue.expected == "non-empty value" for issue in missing)
        assert [issue.reason for issue in missing] == [
            "okf_field_missing:title",
            "okf_field_missing:description",
        ]

    def test_reports_an_unknown_type_with_the_received_value(self, git):
        issues = ValidationService(git).validate_okf_detailed(
            "---\ntype: invented\ntitle: A\ndescription: B\n---\n\nCuerpo.\n"
        )

        assert [issue.code for issue in issues] == ["okf_type_unknown"]
        assert issues[0].actual == "invented"
        assert issues[0].reason == "okf_type_unknown:invented"

    def test_accepts_a_document_that_is_only_frontmatter(self, git):
        content = "---\ntype: report\ntitle: A\ndescription: B\n---"

        issues = ValidationService(git).validate_okf_detailed(content)

        assert issues == []
        assert read_frontmatter(content)["title"] == "A"

    def test_keeps_the_legacy_reason_codes(self, git):
        validation = ValidationService(git)

        assert validation.validate_okf(
            "---\ntype: report\n---\n\nContenido\n"
        ) == ["okf_field_missing:title", "okf_field_missing:description"]
        assert validation.validate_okf("# Sin frontmatter\n") == [
            "okf_frontmatter_missing"
        ]


class TestApplication:
    def test_the_application_produces_one_commit(self, git):
        proposal = ProposalService(git).propose("reports/daily.md", VALID_DOCUMENT)
        before = git.head_commit()

        result = EditService(git).apply(proposal, context())

        assert result.commit
        assert result.commit != before
        assert git.read("reports/daily.md") == VALID_DOCUMENT

    def test_a_conflicting_change_keeps_the_current_content(self, git):
        git.write_atomic("reports/daily.md", "uno\ndos\ntres\n")
        git.commit(["reports/daily.md"], "Informe", context())

        proposal = ProposalService(git).propose(
            "reports/daily.md", "uno\nOTRO\ntres\n", operation_id="op-2"
        )

        # El HEAD avanza con un cambio que solapa el de la propuesta.
        git.write_atomic("reports/daily.md", "uno\nDOS\ntres\n")
        git.commit(["reports/daily.md"], "Otro cambio", context())

        with pytest.raises(RevisionConflictError):
            EditService(git).apply(proposal, context())

        assert git.read("reports/daily.md") == "uno\nDOS\ntres\n"

    def test_a_non_overlapping_change_is_merged(self, git):
        git.write_atomic("reports/daily.md", "uno\ndos\ntres\n")
        git.commit(["reports/daily.md"], "Informe", context())

        proposal = ProposalService(git).propose(
            "reports/daily.md", "UNO\ndos\ntres\n", operation_id="op-2"
        )

        git.write_atomic("reports/daily.md", "uno\ndos\ntres\ncuatro\n")
        git.commit(["reports/daily.md"], "Otro cambio", context())

        result = EditService(git).apply(proposal, context())

        assert result.commit
        content = git.read("reports/daily.md")
        assert "UNO" in content
        assert "cuatro" in content

    @pytest.mark.asyncio
    async def test_the_conflict_variant_returns_the_context(self, git):
        git.write_atomic("reports/daily.md", "uno\ndos\ntres\n")
        git.commit(["reports/daily.md"], "Informe", context())

        proposal = ProposalService(git).propose(
            "reports/daily.md", "uno\nOTRO\ntres\n", operation_id="op-2"
        )

        git.write_atomic("reports/daily.md", "uno\nDOS\ntres\n")
        git.commit(["reports/daily.md"], "Otro cambio", context())

        commit, conflict = await EditService(git).apply_or_conflict(
            proposal, context()
        )

        assert commit is None
        assert conflict is not None
        assert conflict.conflict is True
        assert conflict.conflict_diff

    @pytest.mark.asyncio
    async def test_a_valid_conflict_resolution_is_committed(self, git):
        resolved = VALID_DOCUMENT.replace(
            "Contenido del informe.", "Contenido actualizado y propuesto."
        )
        git.write_atomic("reports/daily.md", VALID_DOCUMENT)
        git.commit(["reports/daily.md"], "Informe", context())

        proposal = ProposalService(git).propose(
            "reports/daily.md",
            VALID_DOCUMENT.replace("Contenido del informe.", "Contenido propuesto."),
            operation_id="op-2",
        )
        git.write_atomic(
            "reports/daily.md",
            VALID_DOCUMENT.replace("Contenido del informe.", "Contenido actualizado."),
        )
        git.commit(["reports/daily.md"], "Otro cambio", context())
        resolver = FakeConflictResolver(resolved)

        commit, conflict = await EditService(git).apply_or_conflict(
            proposal, context(), resolver=resolver
        )

        assert conflict is None
        assert commit is not None
        assert git.read("reports/daily.md") == resolved
        assert resolver.calls == [
            {
                "path": "reports/daily.md",
                "base": VALID_DOCUMENT,
                "current": VALID_DOCUMENT.replace(
                    "Contenido del informe.", "Contenido actualizado."
                ),
                "incoming": VALID_DOCUMENT.replace(
                    "Contenido del informe.", "Contenido propuesto."
                ),
            }
        ]

    @pytest.mark.asyncio
    async def test_an_invalid_conflict_resolution_is_not_committed(self, git):
        git.write_atomic("reports/daily.md", VALID_DOCUMENT)
        git.commit(["reports/daily.md"], "Informe", context())

        proposal = ProposalService(git).propose(
            "reports/daily.md",
            VALID_DOCUMENT.replace("Contenido del informe.", "Contenido propuesto."),
            operation_id="op-2",
        )
        current = VALID_DOCUMENT.replace(
            "Contenido del informe.", "Contenido actualizado."
        )
        git.write_atomic("reports/daily.md", current)
        latest = git.commit(["reports/daily.md"], "Otro cambio", context())
        head = git.head_commit()
        resolver = FakeConflictResolver("# Sin frontmatter\n")

        commit, conflict = await EditService(git).apply_or_conflict(
            proposal, context(), resolver=resolver
        )

        assert commit is None
        assert conflict is not None
        assert conflict.conflict is True
        assert git.read("reports/daily.md") == current
        assert git.head_commit() == head
        assert latest.commit == head
