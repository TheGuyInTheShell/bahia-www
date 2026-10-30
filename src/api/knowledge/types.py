"""Contratos HTTP de la API de Knowledge."""

from typing import Literal

from pydantic import BaseModel, Field

from src.modules.documents.search.schemas import SearchHit


class KnowledgeSearchRequest(BaseModel):
    content: str | None = Field(
        default=None,
        max_length=20_000,
        description=(
            "Bubble text that starts with an explicit $[...] command. The backend "
            "validates it and refines it with the configured model when needed."
        ),
    )
    query: str = Field(default="", max_length=4000)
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
    mode: Literal["search", "search:one"] = "search"


class KnowledgeFindRequest(BaseModel):
    content: str = Field(
        min_length=1,
        max_length=20_000,
        description="Complete explicit bubble starting with $[find].",
    )
    area: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        pattern=r"^[a-zA-Z0-9_-]+$",
    )


class KnowledgeCommitAreaChoice(BaseModel):
    category: str
    area: str
    description: str


class KnowledgeCommitRequest(BaseModel):
    content: str = Field(default="", max_length=200_000)
    operation_id: str = Field(min_length=1, max_length=80)
    type: str | None = Field(default=None, max_length=40)
    area: str | None = Field(default=None, max_length=80)
    action: Literal["prepare", "approve", "reject"] = "prepare"


class KnowledgeCommitResponse(BaseModel):
    operation_id: str
    status: Literal["ready", "needs_clarification", "committed", "rejected"]
    content: str
    normalized: bool
    model: str
    type: str = ""
    category: str = ""
    area: str = ""
    needs: Literal["", "type", "area"] = ""
    type_confidence: float = 0.0
    area_confidence: float = 0.0
    type_choices: list[str] = Field(default_factory=list)
    area_choices: list[KnowledgeCommitAreaChoice] = Field(default_factory=list)
    message: str = ""
    path: str = ""
    commit: str = ""
    reference: str = ""
    document_index_status: str = ""
    commit_artifact_status: str = ""


class KnowledgeCommitTypesResponse(BaseModel):
    types: list[str] = Field(default_factory=list)


class KnowledgeSearchResponse(BaseModel):
    scope: str = "global"
    retrieval: str = "lexical"
    ambiguous: bool = False
    clarification: str | None = None
    hits: list[SearchHit]


class KnowledgeFindResponse(BaseModel):
    scope: str = "global"
    retrieval: str = "semantic"
    clarification: str | None = None
    summary: str | None = None
    citations: list[str] = Field(default_factory=list)
