"""Schemas del módulo de KnowledgeRelation."""

from datetime import datetime

from pydantic import BaseModel


class KnowledgeRelationRead(BaseModel):
    id: int
    from_document_ref_id: int
    to_document_ref_id: int
    relation_type: str
    source_workspace_id: int | None = None
    source_commit: str | None = None
    created_by_user_id: int
    created_at: datetime | None = None


class KnowledgeRelationWrite(BaseModel):
    from_document_ref_id: int
    to_document_ref_id: int
    relation_type: str
    source_workspace_id: int | None = None
    source_commit: str | None = None
