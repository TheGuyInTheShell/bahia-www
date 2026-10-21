"""Errores del módulo de Invitation."""

from ..exceptions import WorkspaceError


class InvitationError(WorkspaceError):
    message = "The invitation is not valid."
    code = "INVITATION_INVALID"


class InvitationExpiredError(InvitationError):
    message = "The invitation has expired."
    code = "INVITATION_EXPIRED"


class InvitationRevokedError(InvitationError):
    message = "The invitation has been revoked."
    code = "INVITATION_REVOKED"


class InvitationAlreadyRedeemedError(InvitationError):
    message = "The invitation has already been redeemed."
    code = "INVITATION_ALREADY_REDEEMED"
