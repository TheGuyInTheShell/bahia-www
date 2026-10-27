"""Promoción de contenido del Workspace al corpus de Knowledge.

Solo el owner confirma. La promoción crea un commit separado en el
repositorio global y conserva la procedencia. Los duplicados se muestran
pero no bloquean.
"""

from pathlib import Path

import pytest

from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.knowledge.promotion.approval import ApprovalPolicy
from src.modules.knowledge.promotion.services import (
    REASON_AREA_MISSING,
    REASON_AREA_MISMATCH,
    REASON_CATEGORY_NOT_PROMOTABLE,
    REASON_DUPLICATE,
    REASON_OKF,
    PromotionService,
)

VALID_DOCUMENT = """---
type: report
title: Informe diario
description: Resumen de la jornada
---

# Informe diario

Contenido del informe.
"""

AREA_INDEX = """---
type: report
title: Compartido
description: Contenido compartido del corpus
---

Contenido transversal.
"""


@pytest.fixture
def source(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "workspace", repo_id="workspace-1")
    service.ensure_repository()
    service.write_atomic("reports/daily.md", VALID_DOCUMENT)
    service.commit(
        ["reports/daily.md"],
        "Informe",
        CommitContext(user_id=1, user_label="Ana", operation_id="op-1"),
    )
    return service


@pytest.fixture
def target(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "knowledge", repo_id="knowledge-1")
    service.ensure_repository()
    service.write_atomic("reports/shared/index.md", AREA_INDEX)
    service.commit(
        ["reports/shared/index.md"],
        "Índice",
        CommitContext(user_id=1, user_label="Ana", operation_id="op-0"),
    )
    return service


def context() -> CommitContext:
    return CommitContext(
        user_id=1,
        user_label="Ana",
        actor_profile_id=10,
        actor_title="Owner",
        session_id=100,
        operation_id="op-2",
    )


class TestProposal:
    def test_a_valid_document_in_a_valid_area_is_proposed(self, source, target):
        proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="shared",
        )

        assert reasons == []
        assert proposal.validation_passed is True
        assert proposal.target_path == "reports/shared/daily.md"
        assert proposal.source_commit
        assert proposal.source_content_hash
        assert proposal.diff

    def test_a_workflow_target_keeps_the_area_and_document_name(self, source, target):
        source.write_atomic(
            "workflows/deploy.md",
            "---\ntype: workflow\ntitle: Despliegue\ndescription: Flujo\n---\n\n"
            "El despliegue se valida antes de publicar.\n",
        )
        source.commit(
            ["workflows/deploy.md"],
            "Despliegue",
            CommitContext(user_id=1, user_label="Ana", operation_id="op-1"),
        )
        target.write_atomic(
            "workflows/sistemas/index.md",
            "---\ntype: workflow\ntitle: Sistemas\ndescription: Flujos de sistemas\n---\n\n"
            "Flujos de sistemas.\n",
        )
        target.commit(
            ["workflows/sistemas/index.md"],
            "Área de sistemas",
            CommitContext(user_id=1, user_label="Ana", operation_id="op-0"),
        )

        proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="workflows/deploy.md",
            target_category="workflows",
            target_area="sistemas",
        )

        assert reasons == []
        assert proposal.target_path == "workflows/sistemas/deploy.md"

    def test_jobs_are_not_promotable(self, source, target):
        _proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="jobs",
            target_area="shared",
        )

        assert REASON_CATEGORY_NOT_PROMOTABLE in reasons

    def test_a_document_without_okf_is_rejected(self, source, target):
        source.write_atomic("reports/raw.md", "# Sin frontmatter\n")
        source.commit(
            ["reports/raw.md"],
            "Documento",
            CommitContext(user_id=1, user_label="Ana", operation_id="op-1"),
        )

        _proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="reports/raw.md",
            target_category="reports", target_area="shared",
        )

        assert REASON_OKF in reasons

    def test_a_missing_area_index_is_rejected(self, source, target):
        _proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="inexistente",
        )

        assert REASON_AREA_MISSING in reasons

    def test_a_type_mismatch_with_the_area_is_rejected(self, source, target):
        source.write_atomic(
            "decisions/plan.md",
            "---\ntype: decision\ntitle: Plan\ndescription: Un plan\n---\n\nPlan.\n",
        )
        source.commit(
            ["decisions/plan.md"],
            "Plan",
            CommitContext(user_id=1, user_label="Ana", operation_id="op-1"),
        )

        _proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="decisions/plan.md",
            target_category="reports", target_area="shared",
        )

        assert REASON_AREA_MISMATCH in reasons

    def test_the_proposal_does_not_write(self, source, target):
        head = target.head_commit()

        PromotionService(source, target).propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="shared",
        )

        assert target.head_commit() == head
        assert not target.exists("reports/shared/daily.md")

    def test_a_duplicate_is_shown_but_does_not_block(self, source, target):
        target.write_atomic("reports/shared/daily.md", VALID_DOCUMENT)
        target.commit(
            ["reports/shared/daily.md"],
            "Copia",
            CommitContext(user_id=1, user_label="Ana", operation_id="op-0"),
        )

        proposal, reasons = PromotionService(source, target).propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="shared",
        )

        assert proposal.duplicate_candidates
        assert proposal.duplicate_candidates[0].path == (
            "reports/shared/daily.md"
        )
        assert reasons == []


class TestConfirmation:
    @pytest.mark.asyncio
    async def test_the_confirmation_creates_a_separate_commit(self, source, target):
        service = PromotionService(source, target)
        proposal, _reasons = service.propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="shared",
        )
        source_head = source.head_commit()
        target_head = target.head_commit()

        result = await service.confirm(proposal, context())

        assert result.commit != target_head
        assert source.head_commit() == source_head
        assert target.exists("reports/shared/daily.md")

    @pytest.mark.asyncio
    async def test_the_commit_keeps_the_provenance(self, source, target):
        service = PromotionService(source, target)
        proposal, _reasons = service.propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="shared",
        )

        await service.confirm(proposal, context())

        message = target._run("log", "-1", "--format=%B").stdout
        assert "Bah-ia-User: Ana" in message
        assert "Bah-ia-Operation: op-2" in message

    @pytest.mark.asyncio
    async def test_an_invalid_proposal_cannot_be_confirmed(self, source, target):
        service = PromotionService(source, target)
        proposal, _reasons = service.propose(
            workspace_id=7,
            source_path="reports/daily.md",
            target_category="reports", target_area="inexistente",
        )

        with pytest.raises(ValueError):
            await service.confirm(proposal, context())


class TestApprovalPolicy:
    def test_the_admin_approval_is_off_by_default(self):
        policy = ApprovalPolicy.from_settings()

        assert policy.requires_admin_approval() is False

    def test_the_knowledge_editor_capability_is_off_by_default(self):
        policy = ApprovalPolicy.from_settings()

        assert policy.knowledge_editor_enabled is False
        assert policy.can_edit_globally(["knowledge_editor"]) is False

    def test_the_knowledge_editor_needs_the_explicit_grant(self):
        policy = ApprovalPolicy(knowledge_editor_enabled=True)

        assert policy.can_edit_globally(["knowledge_editor"]) is True
        assert policy.can_edit_globally(["read", "edit"]) is False

    def test_the_admin_approval_can_be_enabled(self):
        policy = ApprovalPolicy(admin_approval_required=True)

        assert policy.requires_admin_approval() is True
