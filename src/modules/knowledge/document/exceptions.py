"""Errores del módulo de KnowledgeDocument."""

from ..exceptions import KnowledgeError


class KnowledgeDocumentNotFoundError(KnowledgeError):
    message = "Knowledge document not found."
    code = "KNOWLEDGE_DOCUMENT_NOT_FOUND"
