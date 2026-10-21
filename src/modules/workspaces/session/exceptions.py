"""Errores del módulo de ChatSession."""

from ..exceptions import WorkspaceError


class SessionNotFoundError(WorkspaceError):
    message = "Session not found."
    code = "SESSION_NOT_FOUND"


class ActorRequiredError(WorkspaceError):
    message = "The session must select an actor profile of the authenticated user."
    code = "ACTOR_PROFILE_REQUIRED"
