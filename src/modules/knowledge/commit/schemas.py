"""Schemas del commit explícito a Knowledge."""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from .constants import COMMIT_READY


@dataclass(frozen=True)
class AreaChoice:
    """Área existente ofrecida como opción de destino, con su alcance."""

    category: str
    area: str
    description: str


@dataclass(frozen=True)
class DocumentClarificationChoice:
    """Elección humana para un documento concreto de la operación."""

    document_id: str
    document_type: str = ""
    area: str = ""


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


class PreparedDocumentLink(BaseModel):
    """Enlace Markdown propuesto hacia otro destino canónico del corpus."""

    model_config = ConfigDict(frozen=True)

    path: str
    title: str
    description: str = ""


class CommitCheckpoint(BaseModel):
    """Documento validado y persistido antes de completar el conjunto.

    Un checkpoint conserva el borrador validado de una perspectiva para que
    una preparación fallida pueda reanudarse sin repetir los pasos ya
    completados. Los enlaces definitivos se recalculan al cerrar el conjunto.
    """

    model_config = ConfigDict(frozen=True)

    document_id: str
    perspective: str
    specialist: str = ""
    content: str
    document_type: str = ""
    category: str = ""
    area: str = ""
    title: str = ""
    links: tuple[PreparedDocumentLink, ...] = ()
    rectification_status: str = ""
    rectification_attempts: int = 0


class CommitJournal(BaseModel):
    """Traza de la etapa de aprobación para recuperar un fallo parcial."""

    model_config = ConfigDict(frozen=True)

    action: str = ""
    stage: str = ""
    commit: str = ""
    document_index_status: str = ""
    commit_artifact_status: str = ""
    failure_code: str = ""
    at: str = ""


class PreparedCommitDocument(BaseModel):
    """Documento preparado dentro de una operación multi-documento.

    Conserva su cuerpo, su destino validable, los enlaces que lo relacionan
    con otros documentos y el estado del especialista y de la rectificación
    que lo produjeron. El destino se resuelve en el backend; la extensión no
    reenvía estos datos para aprobarlos.
    """

    model_config = ConfigDict(frozen=True)

    document_id: str
    content: str
    document_type: str = ""
    category: str = ""
    area: str = ""
    title: str = ""
    path: str = ""
    perspective: str = ""
    status: str = COMMIT_READY
    links: tuple[PreparedDocumentLink, ...] = ()
    specialist: str = ""
    specialist_status: str = ""
    rectification_status: str = ""
    rectification_attempts: int = 0
    message: str = ""
    commit: str = ""
    reference: str = ""


class CommitClarification(BaseModel):
    """Aclaración pendiente sobre el conjunto preparado.

    ``needs`` describe qué falta decidir; las opciones solo se exponen para
    que la persona elija un destino ya autorizado.
    """

    model_config = ConfigDict(frozen=True)

    needs: str
    message: str = ""
    document_ids: tuple[str, ...] = ()
    type_choices: tuple[str, ...] = ()
    area_choices: tuple[AreaChoice, ...] = ()


class CommitDecision(BaseModel):
    """Decisión final de la operación, conservada como traza mínima."""

    model_config = ConfigDict(frozen=True)

    action: str
    status: str
    at: str = ""
    user_id: int = 0
    commit: str = ""
    message: str = ""
    document_index_status: str = ""
    commit_artifact_status: str = ""


class CommitOperationSnapshot(BaseModel):
    """Snapshot completo persistido en la operación de commit."""

    model_config = ConfigDict(frozen=True)

    stage: str = ""
    documents: tuple[PreparedCommitDocument, ...] = ()
    checkpoints: tuple[CommitCheckpoint, ...] = ()
    clarification: CommitClarification | None = None
    decision: CommitDecision | None = None
    journal: CommitJournal | None = None

    def to_record(self) -> dict:
        """Forma JSON que vive en la columna ``snapshot``."""
        return self.model_dump(mode="json")

    @classmethod
    def from_record(cls, data: dict | None) -> "CommitOperationSnapshot":
        """Reconstruye el snapshot tipado desde la columna."""
        return cls.model_validate(data or {})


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
    documents: tuple[PreparedCommitDocument, ...] = ()
    clarification: CommitClarification | None = None
    decision: CommitDecision | None = None
    stage: str = ""
    checkpoints: tuple[CommitCheckpoint, ...] = ()
    journal: CommitJournal | None = None
