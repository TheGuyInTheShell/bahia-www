"""Schemas de la búsqueda en el workspace."""

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    """Petición de búsqueda.

    Sin área, la búsqueda cubre el corpus global de Knowledge y el
    workspace activo. Con área, solo esa área.
    """

    query: str = Field(min_length=1)
    area: str | None = Field(
        default=None,
        description=(
            "Semantic area slug. When present, searches every category under "
            "that area; when absent, searches the whole workspace corpus."
        ),
    )
    limit: int = Field(default=10, ge=1, le=50)
    language: str | None = None


class SearchHitRead(BaseModel):
    """Fragmento recuperado con su fuente estable."""

    reference: str
    path: str
    commit: str
    excerpt: str
    score: float
    document_id: str = ""
    scope: str = "workspace"
