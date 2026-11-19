"""Errores del módulo de autorización."""

from ..exceptions import WorkspaceError


class AuthorizationError(WorkspaceError):
    message = "The request could not be authorized."
    code = "AUTHORIZATION_ERROR"
    status_code = 403


class ActorImpersonationError(AuthorizationError):
    """El Actor pertenece a otro User o a otro Workspace."""

    message = "The actor profile does not belong to the authenticated user."
    code = "ACTOR_IMPERSONATION_DENIED"
    status_code = 403
