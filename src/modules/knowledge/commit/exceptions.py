"""Errores del commit explícito a Knowledge."""

from ..exceptions import KnowledgeError


class CategoryNotPromotableError(KnowledgeError):
    message = "That document type cannot be committed to shared Knowledge."
    code = "CATEGORY_NOT_PROMOTABLE"


class AreaNotFoundError(KnowledgeError):
    message = "No Knowledge area matches the document."
    code = "AREA_NOT_FOUND"


class AreaAmbiguousError(KnowledgeError):
    message = "More than one Knowledge area matches the document."
    code = "AREA_AMBIGUOUS"


class CommitConflictError(KnowledgeError):
    message = "The operation already produced a different document."
    code = "COMMIT_CONFLICT"
