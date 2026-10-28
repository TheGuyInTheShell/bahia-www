"""Errores del dominio de documentos."""

from typing import TypeVar

from core.lib.decorators.exceptions import BaseError, ServiceResult as CoreServiceResult

T = TypeVar("T")


class DocumentError(BaseError):
    """Base de los errores del dominio de documentos."""

    message = "A document error occurred."
    code = "DOCUMENT_ERROR"


class DocumentNotFoundError(DocumentError):
    message = "Document not found."
    code = "DOCUMENT_NOT_FOUND"


class PathNotAllowedError(DocumentError):
    message = "The path is outside the allowed scope."
    code = "PATH_NOT_ALLOWED"


class PathNotAllowedDocumentError(DocumentError):
    message = "The document path is outside the allowed scope."
    code = "PATH_NOT_ALLOWED"


class RevisionConflictError(DocumentError):
    """El HEAD avanzó y los cambios se solapan."""

    message = "The document changed since the revision it was based on."
    code = "REVISION_CONFLICT"


class MergeConflictError(DocumentError):
    message = "The changes overlap and cannot be merged automatically."
    code = "MERGE_CONFLICT"


class OkfValidationError(DocumentError):
    message = "The document does not satisfy the OKF schema."
    code = "OKF_VALIDATION_FAILED"


class IndexStaleError(DocumentError):
    message = "The index of the document is stale."
    code = "INDEX_STALE"


class ValidationFailedError(DocumentError):
    message = "The proposal did not pass validation."
    code = "VALIDATION_FAILED"


class CommitFailedError(DocumentError):
    message = "The commit could not be created."
    code = "COMMIT_FAILED"


ServiceResult = CoreServiceResult[T]
