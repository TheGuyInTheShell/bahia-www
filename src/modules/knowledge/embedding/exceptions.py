"""Errores del módulo de KnowledgeEmbedding."""

from ..exceptions import KnowledgeError


class EmbeddingIndexError(KnowledgeError):
    message = "The knowledge index could not be updated."
    code = "KNOWLEDGE_INDEX_ERROR"
    status_code = 400
