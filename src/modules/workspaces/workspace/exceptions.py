"""Errores del módulo de Workspace."""

from ..exceptions import WorkspaceError


class WorkspaceNotFoundError(WorkspaceError):
    message = "Workspace not found."
    code = "WORKSPACE_NOT_FOUND"
    status_code = 404


class WorkspaceArchivedError(WorkspaceError):
    message = "The workspace is archived and read-only."
    code = "WORKSPACE_ARCHIVED"
    status_code = 409
