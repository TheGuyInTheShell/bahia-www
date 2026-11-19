"""Errores del módulo de Invitation."""

from ..exceptions import WorkspaceError


class InvitationError(WorkspaceError):
    message = "The invitation is not valid."
    code = "INVITATION_INVALID"
    status_code = 404


class InvitationExpiredError(InvitationError):
    message = "The invitation has expired."
    code = "INVITATION_EXPIRED"
    status_code = 409


class InvitationRevokedError(InvitationError):
    message = "The invitation has been revoked."
    code = "INVITATION_REVOKED"
    status_code = 409


class InvitationAlreadyRedeemedError(InvitationError):
    message = "The invitation has already been redeemed."
    code = "INVITATION_ALREADY_REDEEMED"
    status_code = 409
