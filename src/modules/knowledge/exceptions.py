"""Errores base del dominio de Knowledge."""

from typing import TypeVar

from core.lib.decorators.exceptions import BaseError, ServiceResult as CoreServiceResult

T = TypeVar("T")


class KnowledgeError(BaseError):
    """Base de los errores de dominio del área de Knowledge."""

    message = "A knowledge error occurred."
    code = "KNOWLEDGE_ERROR"


class ValidationFailedError(KnowledgeError):
    message = "The request did not pass validation."
    code = "VALIDATION_FAILED"


ServiceResult = CoreServiceResult[T]
