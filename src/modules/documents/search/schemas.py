"""Schemas del servicio de lectura y búsqueda."""

from dataclasses import dataclass, field
from pydantic import BaseModel, Field, model_validator


@dataclass(frozen=True)
class DocumentSummary:
    """Documento con su procedencia."""

    id: str
    path: str
    title: str
    head_commit: str
    content_hash: str
    index_status: str = "ready"
    area: str = ""
    category: str = ""


@dataclass(frozen=True)
class SearchHit:
    """Fragmento recuperado con su fuente estable."""

    reference: str
    path: str
    commit: str
    excerpt: str
    score: float
    document_id: str = ""
    chunk_id: str = ""
    source_kind: str = "document"
    scope: str = "knowledge"
    workspace_id: int | None = None
    repo_ref: str = ""
    commit_sha: str | None = None
    index_status: str = "ready"


@dataclass(frozen=True)
class IndexedChunk:
    """Fragmento vectorizado de un documento canónico."""

    path: str
    content_hash: str
    commit: str
    chunk_id: str
    vector: tuple[float, ...]
    index_status: str = "ready"


@dataclass(frozen=True)
class KnowledgeSearchResultSet:
    """Resultados y el tipo de recuperación que los produjo.

    ``partial_coverage`` indica que la investigación guiada se detuvo
    antes de agotar los destinos autorizados (cuota o repetición);
    ``clarification`` porta la pregunta que la persona debe responder
    cuando ningún destino es claro.
    """

    hits: list[SearchHit] = field(default_factory=list)
    retrieval: str = "lexical"
    partial_coverage: bool = False
    termination: str = "completed"
    clarification: str | None = None


@dataclass(frozen=True)
class KnowledgeGetRequest:
    """Referencia emitida por Knowledge y selección opcional de líneas."""

    reference: str
    start_line: int | None = None
    end_line: int | None = None


class KnowledgeGetItemInput(BaseModel):
    """Entrada compartida para API y MCP; contiene referencias, no rutas."""

    reference: str = Field(min_length=1, max_length=300)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_line_range(self):
        if (self.start_line is None) != (self.end_line is None):
            raise ValueError("start_line and end_line must be provided together.")
        if self.start_line is not None and self.end_line is not None:
            if self.end_line < self.start_line:
                raise ValueError("end_line must be greater than or equal to start_line.")
            if self.end_line - self.start_line + 1 > 500:
                raise ValueError("A block cannot exceed 500 lines.")
        return self


@dataclass(frozen=True)
class KnowledgeGetResult:
    """Contenido leído o motivo por el que una referencia no pudo leerse."""

    reference: str
    status: str
    path: str = ""
    content: str = ""
    start_line: int | None = None
    end_line: int | None = None
