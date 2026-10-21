"""Errores del módulo de Actor."""

from ..exceptions import WorkspaceError


class ActorProfileRequiredError(WorkspaceError):
    message = "The actor profile must be completed before continuing."
    code = "ACTOR_PROFILE_REQUIRED"


class ActorProfileNotFoundError(WorkspaceError):
    message = "Actor profile not found for this user and workspace."
    code = "ACTOR_PROFILE_NOT_FOUND"
