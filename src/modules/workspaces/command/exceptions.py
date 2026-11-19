"""Errores del concepto CommandLog."""

from ..exceptions import WorkspaceError


class CommandLogError(WorkspaceError):
    message = "The command log entry could not be resolved."
    code = "COMMAND_LOG_ERROR"
    status_code = 400
