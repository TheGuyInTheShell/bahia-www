"""Contratos HTTP de la API de Knowledge."""

from typing import Literal

from pydantic import BaseModel, Field

from src.modules.documents.search.schemas import SearchHit


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    area: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        pattern=r"^[a-zA-Z0-9_-]+$",
        description=(
            "Semantic area slug. When present, searches every category under "
            "that area; when absent, searches the whole corpus."
        ),
    )
    limit: int = Field(default=10, ge=1, le=50)
    mode: Literal["search", "search:one", "find"] = "search"


class KnowledgeCommitRequest(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    operation_id: str = Field(min_length=1, max_length=80)
    type: str = Field(min_length=1, max_length=40)
    area: str = Field(min_length=1, max_length=80)


class KnowledgeCommitResponse(BaseModel):
    path: str
    commit: str
    reference: str
    category: str
    area: str
    document_index_status: str = "stale"
    commit_artifact_status: str = "stale"


class KnowledgeCommitAreaChoice(BaseModel):
    category: str
    area: str
    description: str


class KnowledgeCommitPrepareRequest(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    type: str | None = Field(default=None, max_length=40)
    area: str | None = Field(default=None, max_length=80)


class KnowledgeCommitPrepareResponse(BaseModel):
    content: str
    normalized: bool
    model: str
    status: Literal["ready", "needs_clarification"]
    category: str
    area: str
    type: str = ""
    needs: Literal["", "type", "area"] = ""
    type_confidence: float = 0.0
    area_confidence: float = 0.0
    type_choices: list[str] = Field(default_factory=list)
    area_choices: list[KnowledgeCommitAreaChoice] = Field(default_factory=list)
    message: str = ""


class KnowledgeCommitTypesResponse(BaseModel):
    types: list[str] = Field(default_factory=list)


class KnowledgeSearchResponse(BaseModel):
    scope: str = "global"
    retrieval: str = "lexical"
    ambiguous: bool = False
    hits: list[SearchHit]
    summary: str | None = None
    citations: list[str] = Field(default_factory=list)
