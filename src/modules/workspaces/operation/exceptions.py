"""Errores del módulo de Operation."""

from ..exceptions import WorkspaceError


class OperationNotFoundError(WorkspaceError):
    message = "Operation not found."
    code = "OPERATION_NOT_FOUND"
    status_code = 404


class IdempotencyKeyReusedError(WorkspaceError):
    """La misma clave con un cuerpo distinto."""

    message = "The idempotency key was already used with a different request."
    code = "IDEMPOTENCY_KEY_REUSED"
    status_code = 409


class IdempotencyKeyRequiredError(WorkspaceError):
    message = "The Idempotency-Key header is required for this operation."
    code = "IDEMPOTENCY_KEY_REQUIRED"
    status_code = 400
