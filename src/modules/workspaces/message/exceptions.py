"""Errores del módulo de Message."""

from ..exceptions import WorkspaceError


class MessageTooLargeError(WorkspaceError):
    message = "The message exceeds the configured maximum size."
    code = "MESSAGE_TOO_LARGE"


class RecipientNotFoundError(WorkspaceError):
    message = "The recipient is not reachable from this workspace."
    code = "RECIPIENT_NOT_FOUND"
