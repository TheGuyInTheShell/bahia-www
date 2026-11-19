"""Errores del módulo de Membership."""

from ..exceptions import WorkspaceError


class MembershipNotFoundError(WorkspaceError):
    message = "Membership not found."
    code = "MEMBERSHIP_NOT_FOUND"
    status_code = 404
