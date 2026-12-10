"""Contratos HTTP de la API de Knowledge."""

from typing import Literal

from pydantic import BaseModel, Field

from src.modules.documents.search.schemas import KnowledgeGetItemInput, SearchHit

KnowledgeOutputFormat = Literal[
    "references", "raw", "summary", "synthesis", "mixed"
]

CommitStatus = Literal["ready", "needs_clarification", "committed", "rejected"]
CommitNeed = Literal["", "type", "area", "document"]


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
    output_format: KnowledgeOutputFormat | None = None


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
    output_format: KnowledgeOutputFormat | None = None


class KnowledgeGetRequest(BaseModel):
    items: list[KnowledgeGetItemInput] = Field(min_length=1, max_length=50)


class KnowledgeGetItemResponse(BaseModel):
    reference: str
    status: Literal["ok", "not_found", "stale"]
    path: str = ""
    content: str = ""
    start_line: int | None = None
    end_line: int | None = None


class KnowledgeGetResponse(BaseModel):
    items: list[KnowledgeGetItemResponse] = Field(default_factory=list)


class KnowledgeContextVersionResponse(BaseModel):
    version: str


class KnowledgeCommitAreaChoice(BaseModel):
    category: str
    area: str
    description: str


class KnowledgeCommitClarificationChoice(BaseModel):
    document_id: str = Field(min_length=1, max_length=120)
    type: str | None = Field(default=None, max_length=40)
    area: str | None = Field(default=None, max_length=80)


class KnowledgeCommitRequest(BaseModel):
    content: str = Field(default="", max_length=200_000)
    operation_id: str = Field(min_length=1, max_length=80)
    type: str | None = Field(default=None, max_length=40)
    area: str | None = Field(default=None, max_length=80)
    action: Literal["prepare", "approve", "reject", "decline"] = "prepare"
    perspectives: list[str] | None = None
    clarifications: list[KnowledgeCommitClarificationChoice] = Field(
        default_factory=list
    )


class KnowledgeCommitDocumentLink(BaseModel):
    path: str
    title: str = ""
    description: str = ""


class KnowledgeCommitPreparedDocument(BaseModel):
    document_id: str
    content: str
    type: str = ""
    category: str = ""
    area: str = ""
    title: str = ""
    path: str = ""
    status: str
    links: list[KnowledgeCommitDocumentLink] = Field(default_factory=list)
    specialist: str = ""
    specialist_status: str = ""
    rectification_status: str = ""
    rectification_attempts: int = 0
    message: str = ""
    commit: str = ""
    reference: str = ""


class KnowledgeCommitClarification(BaseModel):
    needs: str
    message: str = ""
    document_ids: list[str] = Field(default_factory=list)
    type_choices: list[str] = Field(default_factory=list)
    area_choices: list[KnowledgeCommitAreaChoice] = Field(default_factory=list)


class KnowledgeCommitDecision(BaseModel):
    action: str
    status: str
    at: str = ""
    user_id: int = 0
    commit: str = ""
    message: str = ""
    document_index_status: str = ""
    commit_artifact_status: str = ""


class KnowledgeCommitResponse(BaseModel):
    operation_id: str
    status: CommitStatus
    content: str
    normalized: bool
    model: str
    type: str = ""
    category: str = ""
    area: str = ""
    needs: CommitNeed = ""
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
    documents: list[KnowledgeCommitPreparedDocument] = Field(
        default_factory=list
    )
    clarification: KnowledgeCommitClarification | None = None
    decision: KnowledgeCommitDecision | None = None


class KnowledgeCommitTypesResponse(BaseModel):
    types: list[str] = Field(default_factory=list)


class KnowledgeSearchResponse(BaseModel):
    scope: str = "global"
    retrieval: str = "lexical"
    ambiguous: bool = False
    clarification: str | None = None
    partial_coverage: bool = False
    hits: list[SearchHit]
    output_format: KnowledgeOutputFormat = "references"
    content: str | None = None
    citations: list[str] = Field(default_factory=list)
    documents: list[KnowledgeGetItemResponse] = Field(default_factory=list)


class KnowledgeFindResponse(BaseModel):
    scope: str = "global"
    retrieval: str = "semantic"
    clarification: str | None = None
    summary: str | None = None
    citations: list[str] = Field(default_factory=list)
    partial_coverage: bool = False
    output_format: KnowledgeOutputFormat = "synthesis"
    content: str | None = None
    documents: list[KnowledgeGetItemResponse] = Field(default_factory=list)
