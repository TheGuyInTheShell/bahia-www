"""Errores base del dominio de Workspaces.

Cada módulo anidado declara sus propios errores en su ``exceptions.py`` y
los apoya en estas bases compartidas.
"""

from typing import TypeVar

from core.lib.decorators.exceptions import BaseError, ServiceResult as CoreServiceResult

T = TypeVar("T")


class WorkspaceError(BaseError):
    """Base de los errores de dominio del área de Workspaces."""

    message = "A workspace error occurred."
    code = "WORKSPACE_ERROR"
    status_code = 400


class ValidationFailedError(WorkspaceError):
    message = "The request did not pass validation."
    code = "VALIDATION_FAILED"
    status_code = 422


class CapabilityDeniedError(WorkspaceError):
    message = "The user does not have the required capability in this workspace."
    code = "CAPABILITY_DENIED"
    status_code = 403


class ActorProfileRequiredError(WorkspaceError):
    message = "Complete your Actor profile before using this workspace."
    code = "ACTOR_PROFILE_REQUIRED"
    status_code = 409


ServiceResult = CoreServiceResult[T]
