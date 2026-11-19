"""Errores del commit explícito a Knowledge."""

from ..exceptions import KnowledgeError


class CategoryNotPromotableError(KnowledgeError):
    message = "That document type cannot be committed to shared Knowledge."
    code = "CATEGORY_NOT_PROMOTABLE"
    status_code = 422


class AreaNotFoundError(KnowledgeError):
    message = "The chosen Knowledge area is not available for that document type."
    code = "AREA_NOT_FOUND"
    status_code = 404


class AreaUnconfiguredError(KnowledgeError):
    message = (
        "Knowledge has no areas in this category yet. "
        "An administrator must create one before documents can be committed."
    )
    code = "AREA_NOT_CONFIGURED"
    status_code = 409


class CommitConflictError(KnowledgeError):
    message = "The operation already produced a different document."
    code = "COMMIT_CONFLICT"
    status_code = 409


class CommitOperationNotFoundError(KnowledgeError):
    message = "The commit operation does not exist for this user."
    code = "COMMIT_OPERATION_NOT_FOUND"
    status_code = 404


class CommitNotPreparedError(KnowledgeError):
    message = "The commit has no prepared document to approve."
    code = "COMMIT_NOT_PREPARED"
    status_code = 409


class CommitPreparationFailedError(KnowledgeError):
    message = "The promotion could not be prepared."
    code = "COMMIT_PREPARATION_FAILED"
    status_code = 422


class CommitAlreadyCommittedError(KnowledgeError):
    message = "The commit was already written and cannot be rejected."
    code = "COMMIT_ALREADY_COMMITTED"
    status_code = 409


class SpecialistFailedError(KnowledgeError):
    message = "A perspective specialist could not produce its document."
    code = "SPECIALIST_FAILED"
    status_code = 502
