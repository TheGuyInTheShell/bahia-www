"""Errores del commit explícito a Knowledge."""

from ..exceptions import KnowledgeError


class CategoryNotPromotableError(KnowledgeError):
    message = "That document type cannot be committed to shared Knowledge."
    code = "CATEGORY_NOT_PROMOTABLE"


class AreaNotFoundError(KnowledgeError):
    message = "The chosen Knowledge area is not available for that document type."
    code = "AREA_NOT_FOUND"


class AreaUnconfiguredError(KnowledgeError):
    message = (
        "Knowledge has no areas in this category yet. "
        "An administrator must create one before documents can be committed."
    )
    code = "AREA_NOT_CONFIGURED"


class CommitConflictError(KnowledgeError):
    message = "The operation already produced a different document."
    code = "COMMIT_CONFLICT"
