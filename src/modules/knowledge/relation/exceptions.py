"""Errores del módulo de KnowledgeRelation."""

from ..exceptions import KnowledgeError


class RelationNotFoundError(KnowledgeError):
    message = "Knowledge relation not found."
    code = "KNOWLEDGE_RELATION_NOT_FOUND"
    status_code = 400
