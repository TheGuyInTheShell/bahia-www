"""Errores del módulo de KnowledgeArea."""

from ..exceptions import KnowledgeError


class AreaNotFoundError(KnowledgeError):
    message = "Knowledge area not found."
    code = "KNOWLEDGE_AREA_NOT_FOUND"
    status_code = 404


class AreaNotAllowedError(KnowledgeError):
    message = "Only the backend administration can create or edit knowledge areas."
    code = "KNOWLEDGE_AREA_NOT_ALLOWED"
    status_code = 400


class AreaAlreadyExistsError(KnowledgeError):
    message = "A knowledge area with that slug already exists."
    code = "KNOWLEDGE_AREA_ALREADY_EXISTS"
    status_code = 400
