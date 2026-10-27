"""Promoción de contenido del Workspace al corpus de Knowledge.

La promoción es una decisión del **owner** del workspace: propone un
documento, revisa la propuesta y el diff, y la confirma. Al confirmar se
crea un commit **separado** en el repositorio global de Knowledge y una
relación que conserva la procedencia: workspace, documento y commit de
origen.

El contenido de Knowledge es canónico en su propio repositorio: promover
no mueve nada, copia una revisión aprobada y deja constancia de de dónde
vino.
"""

from pathlib import Path

from ...documents.constants import CATEGORY_TYPES, INDEX_FILENAME, PROMOTABLE_CATEGORIES
from ...documents.git.schemas import CommitContext, CommitResult
from ...documents.git.services import GitService
from ...documents.proposal.validation import ValidationService
from ...documents.search.services import read_frontmatter
from .approval import ApprovalPolicy
from .schemas import (
    DuplicateCandidate,
    PromotionProposal,
    PromotionResult,
)

#: Motivos por los que una promoción se rechaza.
REASON_OKF = "okf_invalid"
REASON_CATEGORY_NOT_PROMOTABLE = "category_not_promotable"
REASON_AREA_MISSING = "area_missing"
REASON_AREA_MISMATCH = "area_mismatch"
REASON_NO_PROVENANCE = "provenance_missing"
REASON_PATH_NOT_ALLOWED = "path_not_allowed"
REASON_DUPLICATE = "possible_duplicate"


class PromotionService:
    """Prepara y confirma promociones hacia el corpus global."""

    def __init__(
        self,
        source_git: GitService,
        target_git: GitService,
        area_service=None,
        relation_repository=None,
        policy: ApprovalPolicy | None = None,
    ):
        self._source = source_git
        self._target = target_git
        self._areas = area_service
        self._relations = relation_repository
        self._policy = policy or ApprovalPolicy.from_settings()

    @property
    def policy(self) -> ApprovalPolicy:
        return self._policy

    # --- Propuesta --------------------------------------------------------

    def propose(
        self,
        workspace_id: int,
        source_path: str,
        target_category: str,
        target_area: str,
        content: str = "",
        operation_id: str = "",
    ) -> tuple[PromotionProposal, list[str]]:
        """Prepara la promoción de un documento.

        Devuelve la propuesta y los motivos de rechazo. La lista vacía
        significa que la propuesta puede confirmarse. El destino es una
        categoría y un área; el nombre del archivo se conserva y no se
        duplica la categoría de origen.
        """
        reasons: list[str] = []
        relative = self._source.relative_path(source_path)

        if content == "":
            content = self._source.read(relative)
        source_commit = self._source.head_commit_for(relative)

        category = target_category.strip()
        area = target_area.strip().strip("/")
        if category not in PROMOTABLE_CATEGORIES:
            reasons.append(REASON_CATEGORY_NOT_PROMOTABLE)
        if not area or "/" in area:
            reasons.append(REASON_AREA_MISSING)

        target_path = f"{category}/{area}/{Path(relative).name}"

        if not self._target.is_allowed_document(target_path):
            reasons.append(REASON_PATH_NOT_ALLOWED)

        reasons.extend(self._validate_okf(content))
        reasons.extend(self._validate_area(category, area, content))

        if not source_commit:
            reasons.append(REASON_NO_PROVENANCE)

        duplicates = self.find_duplicates(content)

        existing = ""
        if self._target.exists(target_path):
            existing = self._target.read(target_path)
        diff = self._target.diff_text(target_path, existing, content)

        proposal = PromotionProposal(
            source_workspace_id=workspace_id,
            source_path=relative,
            source_commit=source_commit,
            source_content_hash=self._content_hash(content),
            target_category=category,
            target_area=area,
            target_path=target_path,
            content=content,
            diff=diff,
            operation_id=operation_id,
            duplicate_candidates=duplicates,
            reason_codes=reasons,
            validation_passed=not reasons,
        )
        return proposal, reasons

    def _validate_okf(self, content: str) -> list[str]:
        validator = ValidationService(self._target)
        reasons = validator.validate_okf(content)
        return [REASON_OKF] if reasons else []

    def _validate_area(
        self, target_category: str, target_area: str, content: str
    ) -> list[str]:
        """Comprueba que el contenido corresponde al área de destino."""
        if not target_area or "/" in target_area:
            return [REASON_AREA_MISSING]

        index_path = f"{target_category}/{target_area}/{INDEX_FILENAME}"
        if not self._target.exists(index_path):
            return [REASON_AREA_MISSING]

        index_fields = read_frontmatter(self._target.read(index_path))
        document_fields = read_frontmatter(content)

        expected = index_fields.get("type")
        actual = document_fields.get("type")
        category_type = CATEGORY_TYPES.get(target_category)
        if category_type and actual and actual != category_type:
            return [REASON_AREA_MISMATCH]
        if expected and actual and expected != actual:
            return [REASON_AREA_MISMATCH]

        return []

    def find_duplicates(self, content: str, limit: int = 3) -> list[DuplicateCandidate]:
        """Documentos globales parecidos al contenido propuesto.

        La detección es **asistida**: no bloquea la promoción. El owner
        ve los candidatos y decide si la propuesta aporta algo nuevo.
        """
        from ...ai.embedding.services import LocalEmbeddingProvider, cosine_similarity

        provider = LocalEmbeddingProvider()
        query = provider._project(content)

        candidates: list[DuplicateCandidate] = []
        for path in self._target.list_documents():
            try:
                existing = self._target.read(path)
            except Exception:  # noqa: BLE001 — un documento ilegible no es un duplicado
                continue

            score = cosine_similarity(query, provider._project(existing))
            if score < 0.9:
                continue

            candidates.append(
                DuplicateCandidate(
                    document_id=path,
                    path=path,
                    score=score,
                    reference=path,
                )
            )

        candidates.sort(key=lambda candidate: -candidate.score)
        return candidates[:limit]

    # --- Confirmación -----------------------------------------------------

    async def confirm(
        self,
        proposal: PromotionProposal,
        context: CommitContext,
    ) -> PromotionResult:
        """Confirma la promoción y crea el commit global.

        La promoción es un commit **separado**: no toca el repositorio del
        workspace, que conserva su propio historial. La procedencia se
        registra como relación en la base de Knowledge.
        """
        if not proposal.validation_passed:
            raise ValueError(
                "The promotion did not pass validation and cannot be confirmed."
            )

        self._target.write_atomic(proposal.target_path, proposal.content)
        commit = self._target.commit(
            paths=[proposal.target_path],
            message=(
                f"Promote {proposal.source_path} to "
                f"{proposal.target_category}/{proposal.target_area}"
            ),
            context=context,
            expected_head=self._target.head_commit(),
        )

        relation_id = None
        if self._relations is not None:
            relation = await self._relations.create_relation(
                from_document_ref_id=0,
                to_document_ref_id=0,
                relation_type="promoted_from",
                created_by_user_id=context.user_id,
                source_workspace_id=proposal.source_workspace_id,
                source_commit=proposal.source_commit,
            )
            relation_id = relation.id if relation is not None else None

        return PromotionResult(
            commit=commit.commit,
            target_path=proposal.target_path,
            relation_id=relation_id,
            source_workspace_id=proposal.source_workspace_id,
            source_commit=proposal.source_commit,
        )

    def _content_hash(self, content: str) -> str:
        import hashlib

        return hashlib.sha256(content.encode("utf-8")).hexdigest()
