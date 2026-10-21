"""Errores del módulo de Workspace."""

from ..exceptions import WorkspaceError


class WorkspaceNotFoundError(WorkspaceError):
    message = "Workspace not found."
    code = "WORKSPACE_NOT_FOUND"


class WorkspaceArchivedError(WorkspaceError):
    message = "The workspace is archived and read-only."
    code = "WORKSPACE_ARCHIVED"
