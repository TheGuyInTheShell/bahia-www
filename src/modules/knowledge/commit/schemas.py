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
class AreaChoice:
    """Área existente ofrecida como opción de destino, con su alcance."""

    category: str
    area: str
    description: str


@dataclass(frozen=True)
class KnowledgeCommitPreparation:
    """Documento normalizado, con su destino resuelto o pendiente de aclaración."""

    content: str
    normalized: bool
    model: str
    status: str
    category: str
    area: str
    document_type: str = ""
    needs: str = ""
    type_confidence: float = 0.0
    area_confidence: float = 0.0
    type_choices: tuple[str, ...] = ()
    area_choices: tuple[AreaChoice, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class KnowledgeCommitResult:
    """Resultado verificable de un commit a Knowledge."""

    path: str
    commit: str
    reference: str
    category: str
    area: str
    document_index_status: str = "stale"
    commit_artifact_status: str = "stale"
    artifacts: tuple = ()
