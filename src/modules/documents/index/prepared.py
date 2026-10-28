"""Índice Markdown preparado antes de confirmar el commit Git.

Preparar calcula fragmentos y vectores sin escribirlos: un vector preparado
no es buscable hasta que el commit Git confirma el contenido. Si Git falla,
la preparación se descarta y sigue vigente la versión canónica anterior.
"""

from dataclasses import dataclass, field

from ..search.schemas import DocumentSummary


@dataclass(frozen=True)
class MarkdownSource:
    """Documento y contenido que se van a preparar para indexar."""

    document: DocumentSummary
    content: str


@dataclass(frozen=True)
class PreparedDocumentIndex:
    """Vectores calculados para un Markdown aún no confirmado."""

    path: str
    document_id: str
    content: str
    content_hash: str
    status: str
    model_id: str = ""
    model_version: str = ""
    dimensions: int = 0
    chunks: tuple[dict, ...] = field(default_factory=tuple)
    reason_codes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ready(self) -> bool:
        return self.status == "ready"
