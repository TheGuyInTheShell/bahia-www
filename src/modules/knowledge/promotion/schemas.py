"""Schemas de la promoción a Knowledge."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DuplicateCandidate:
    """Documento global parecido al contenido promovido.

    La detección **no** bloquea por sí sola: se muestra al owner para que
    decida si la propuesta aporta información nueva.
    """

    document_id: str
    path: str
    score: float
    reference: str = ""


@dataclass(frozen=True)
class PromotionProposal:
    """Propuesta de promoción de un documento al corpus global.

    No escribe: lleva el diff y la procedencia para que el owner la
    revise antes de confirmarla.
    """

    source_workspace_id: int
    source_path: str
    source_commit: str
    source_content_hash: str
    target_category: str
    target_area: str
    target_path: str
    content: str
    diff: str
    operation_id: str = ""
    duplicate_candidates: list[DuplicateCandidate] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)
    validation_passed: bool = False


@dataclass(frozen=True)
class PromotionResult:
    """Resultado de confirmar una promoción."""

    commit: str
    target_path: str
    relation_id: int | None = None
    source_workspace_id: int | None = None
    source_commit: str = ""
