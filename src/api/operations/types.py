"""Contratos HTTP de una consulta operativa explícita."""

from pydantic import BaseModel, Field

from src.modules.documents.search.schemas import SearchHit


class QueryOperationRequest(BaseModel):
    """Instrucción individual; el Workspace se toma de la ruta autenticada."""

    instruction: str = Field(min_length=1, max_length=4000)
    operation_id: str = Field(min_length=1, max_length=80)


class QueryOperationTarget(BaseModel):
    id: str
    scope: str
    repo_ref: str
    workspace_id: int | None = None
    category: str
    area: str


class QueryOperationResponse(BaseModel):
    status: str = "completed"
    answer: str | None = None
    citations: list[str] = Field(default_factory=list)
    destinations: list[QueryOperationTarget] = Field(default_factory=list)
    hits: list[SearchHit] = Field(default_factory=list)
    clarification: str | None = None
