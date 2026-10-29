"""Schemas del commit explícito a Knowledge."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AreaChoice:
    """Área existente ofrecida como opción de destino, con su alcance."""

    category: str
    area: str
    description: str


@dataclass(frozen=True)
class KnowledgeCommitPreparation:
    """Documento normalizado, con su destino resuelto o pendiente de aclaración.

    Es también el resultado de una operación ya confirmada: en ese caso
    ``status`` es ``committed`` y los campos de commit vienen informados.
    """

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
    operation_id: str = ""
    path: str = ""
    commit: str = ""
    reference: str = ""
    document_index_status: str = ""
    commit_artifact_status: str = ""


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


@dataclass(frozen=True)
class CommitOperationState:
    """Traza persistida de una operación de commit."""

    id: int
    user_id: int
    operation_id: str
    status: str
    needs: str
    content: str
    prepared_content: str
    document_type: str
    category: str
    area: str
    type_confidence: float
    area_confidence: float
    normalized: bool
    model: str
    path: str
    commit_sha: str
    failure_code: str
