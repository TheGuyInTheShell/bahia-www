"""Errores del módulo de Document."""

from ..exceptions import WorkspaceError


class DocumentNotFoundError(WorkspaceError):
    message = "Document not found."
    code = "DOCUMENT_NOT_FOUND"
    status_code = 404


class ValidationFailedError(WorkspaceError):
    message = "The request did not pass validation."
    code = "VALIDATION_FAILED"
    status_code = 422
