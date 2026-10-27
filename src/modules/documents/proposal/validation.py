"""Validación de una propuesta de edición.

El contrato exige **acuerdo de JEV y LLM** para aceptar un cambio: si
discrepan, o si uno falla, no se escribe nada y se devuelven motivos
accionables. A ese acuerdo se suman las validaciones deterministas:
esquema OKF, correspondencia con el ``index.md`` del área y alcance de
la ruta.

Nada de esto escribe en el repositorio: la validación solo dice si la
propuesta puede aplicarse.
"""

import re

from ..errors import OkfValidationError
from ..git.services import GitService
from ..search.services import read_frontmatter
from .schemas import (
    AGREEMENT_AGREE,
    AGREEMENT_DISAGREE,
    AGREEMENT_UNAVAILABLE,
    EditProposal,
    ValidationResult,
)

#: Campos que el frontmatter OKF debe traer.
OKF_REQUIRED_FIELDS = ("type", "title", "description")

#: Tipos admitidos en el frontmatter OKF.
OKF_ALLOWED_TYPES = (
    "definition",
    "workflow",
    "report",
    "job",
    "artifact",
    "decision",
    "note",
    "guide",
    "recipe",
    "shared",
)

_FRONTMATTER_PATTERN = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


class ValidationService:
    """Valida una propuesta antes de que se escriba."""

    def __init__(self, git: GitService):
        self._git = git

    # --- Validaciones deterministas --------------------------------------

    def validate_okf(self, content: str) -> list[str]:
        """Comprueba el esquema OKF del contenido propuesto.

        Devuelve la lista de motivos de rechazo; vacía significa que el
        esquema se cumple.
        """
        reasons: list[str] = []
        match = _FRONTMATTER_PATTERN.match(content)
        if not match:
            return ["okf_frontmatter_missing"]

        fields = read_frontmatter(content)
        for field in OKF_REQUIRED_FIELDS:
            if not fields.get(field):
                reasons.append(f"okf_field_missing:{field}")

        doc_type = fields.get("type", "")
        if doc_type and doc_type not in OKF_ALLOWED_TYPES:
            reasons.append(f"okf_type_unknown:{doc_type}")

        return reasons

    def validate_area(self, path: str, content: str, area: str = "") -> list[str]:
        """Comprueba la correspondencia con el ``index.md`` del área.

        El índice del área declara su alcance: si el documento propuesto
        no corresponde, la promoción o la edición se rechaza.
        """
        if not area:
            return []

        index_path = f"{area.rstrip('/')}/index.md"
        if not self._git.exists(index_path):
            return [f"area_index_missing:{area}"]

        index_content = self._git.read(index_path)
        index_fields = read_frontmatter(index_content)
        expected_type = index_fields.get("type")
        document_fields = read_frontmatter(content)
        document_type = document_fields.get("type")

        if expected_type and document_type and expected_type != document_type:
            return [f"area_type_mismatch:{area}"]

        return []

    def validate_path(self, path: str) -> list[str]:
        """Comprueba que la ruta está dentro del alcance admitido."""
        try:
            self._git.resolve_path(path)
        except Exception:
            return ["path_not_allowed"]
        if not self._git.is_allowed_document(path):
            return ["path_not_allowed"]
        return []

    # --- Veredicto --------------------------------------------------------

    def validate(
        self,
        proposal: EditProposal,
        semantic_verdict: str = AGREEMENT_UNAVAILABLE,
        model_verdict: str = AGREEMENT_UNAVAILABLE,
        semantic_message: str = "",
        model_message: str = "",
        area: str = "",
    ) -> ValidationResult:
        """Veredicto completo de una propuesta.

        Los validadores externos (``semantic_verdict`` y ``model_verdict``)
        llegan ya resueltos: el servicio solo decide si el conjunto de
        veredictos permite escribir.
        """
        reasons: list[str] = []
        messages: list[str] = []
        results = {
            "jev": semantic_verdict,
            "llm": model_verdict,
        }

        for reason in self.validate_path(proposal.path):
            reasons.append(reason)
            messages.append(f"The path is not allowed: {reason}")

        for reason in self.validate_okf(proposal.proposed_content):
            reasons.append(reason)
            messages.append(f"The document does not satisfy OKF: {reason}")

        for reason in self.validate_area(proposal.path, proposal.proposed_content, area):
            reasons.append(reason)
            messages.append(f"The document does not belong to the area: {reason}")

        if semantic_message:
            messages.append(semantic_message)
        if model_message:
            messages.append(model_message)

        if semantic_verdict == AGREEMENT_DISAGREE or model_verdict == AGREEMENT_DISAGREE:
            reasons.append("validators_disagree")
        elif (
            semantic_verdict == AGREEMENT_UNAVAILABLE
            or model_verdict == AGREEMENT_UNAVAILABLE
        ):
            reasons.append("validator_unavailable")

        passed = not reasons
        if passed:
            agreement = AGREEMENT_AGREE
        elif "validators_disagree" in reasons:
            agreement = AGREEMENT_DISAGREE
        else:
            agreement = AGREEMENT_UNAVAILABLE

        return ValidationResult(
            passed=passed,
            agreement=agreement,
            reason_codes=reasons,
            messages=messages,
            validator_results=results,
        )
