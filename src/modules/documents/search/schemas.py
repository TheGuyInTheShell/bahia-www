"""Schemas del servicio de lectura y búsqueda."""

from dataclasses import dataclass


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
