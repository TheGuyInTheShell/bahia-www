"""Schemas del módulo de Embedding."""

from pydantic import BaseModel


class EmbeddingWrite(BaseModel):
    document_ref_id: int
    content_hash: str
    chunk_id: str
    chunk_text_hash: str
    model_id: str
    model_version: str
    dimensions: int
    vector: list[float]


class EmbeddingRead(BaseModel):
    id: int
    document_ref_id: int
    content_hash: str
    chunk_id: str
    chunk_text_hash: str
    model_id: str
    model_version: str
    dimensions: int
    status: str
