"""Schemas de la propuesta de edición."""

from dataclasses import dataclass, field

#: Acuerdo entre validadores.
AGREEMENT_AGREE = "agree"
AGREEMENT_DISAGREE = "disagree"
AGREEMENT_UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class EditProposal:
    """Propuesta de cambio sobre un documento.

    Existe antes de escribir: la propuesta es auditable y puede
    descartarse sin tocar el repositorio. El diff acompaña siempre a la
    propuesta para que quien la revise vea exactamente qué cambiaría.
    """

    path: str
    base_commit: str
    base_content: str
    proposed_content: str
    diff: str
    operation_id: str = ""
    reason_codes: list[str] = field(default_factory=list)
    validation_passed: bool = False
    validator_agreement: str = ""


@dataclass(frozen=True)
class ValidationResult:
    """Veredicto de la validación de una propuesta.

    El acuerdo de los dos validadores es obligatorio: si discrepan, o si
    uno falla, la propuesta no se aplica.
    """

    passed: bool
    agreement: str
    reason_codes: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    validator_results: dict[str, str] = field(default_factory=dict)
