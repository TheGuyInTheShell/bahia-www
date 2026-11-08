"""Schemas del servicio de lectura y búsqueda."""

from dataclasses import dataclass, field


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
