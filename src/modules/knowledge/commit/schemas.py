"""Schemas del commit explícito a Knowledge."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AreaCandidate:
    """Área que podría recibir el documento, con su afinidad léxica."""

    category: str
    area: str
    path: str
    score: float


@dataclass(frozen=True)
class KnowledgeCommitResult:
    """Resultado verificable de un commit a Knowledge."""

    path: str
    commit: str
    reference: str
    category: str
    area: str
