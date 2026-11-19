"""Errores del dominio de documentos."""

from typing import TypeVar

from core.lib.decorators.exceptions import BaseError, ServiceResult as CoreServiceResult

T = TypeVar("T")


class DocumentError(BaseError):
    """Base de los errores del dominio de documentos."""

    message = "A document error occurred."
    code = "DOCUMENT_ERROR"
    status_code = 400


class DocumentNotFoundError(DocumentError):
    message = "Document not found."
    code = "DOCUMENT_NOT_FOUND"
    status_code = 404


class PathNotAllowedError(DocumentError):
    message = "The path is outside the allowed scope."
    code = "PATH_NOT_ALLOWED"
    status_code = 400


class PathNotAllowedDocumentError(DocumentError):
    message = "The document path is outside the allowed scope."
    code = "PATH_NOT_ALLOWED"
    status_code = 400


class RevisionConflictError(DocumentError):
    """El HEAD avanzó y los cambios se solapan."""

    message = "The document changed since the revision it was based on."
    code = "REVISION_CONFLICT"
    status_code = 409


class MergeConflictError(DocumentError):
    message = "The changes overlap and cannot be merged automatically."
    code = "MERGE_CONFLICT"
    status_code = 400


class OkfValidationError(DocumentError):
    message = "The document does not satisfy the OKF schema."
    code = "OKF_VALIDATION_FAILED"
    status_code = 400


class IndexStaleError(DocumentError):
    message = "The index of the document is stale."
    code = "INDEX_STALE"
    status_code = 400


class ValidationFailedError(DocumentError):
    message = "The proposal did not pass validation."
    code = "VALIDATION_FAILED"
    status_code = 422


class CommitFailedError(DocumentError):
    message = "The commit could not be created."
    code = "COMMIT_FAILED"
    status_code = 500


ServiceResult = CoreServiceResult[T]
