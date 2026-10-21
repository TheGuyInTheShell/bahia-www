"""Errores del runtime de IA.

Los códigos son los del contrato HTTP: un proveedor caído se distingue de
una salida inválida y de un timeout, porque cada uno pide una acción
distinta a quien lo recibe.
"""

from typing import TypeVar

from core.lib.decorators.exceptions import BaseError, ServiceResult as CoreServiceResult

T = TypeVar("T")


class AIError(BaseError):
    """Base de los errores del runtime de IA."""

    message = "The AI runtime could not complete the operation."
    code = "AI_ERROR"


class ProviderUnavailableError(AIError):
    """El proveedor no está configurado o no responde."""

    message = "The provider is not available."
    code = "PROVIDER_UNAVAILABLE"


class ProviderTimeoutError(AIError):
    """El proveedor agotó su tiempo."""

    message = "The provider timed out."
    code = "PROVIDER_TIMEOUT"


class InvalidProviderOutputError(AIError):
    """La salida del proveedor no cumple el contrato."""

    message = "The provider returned an invalid output."
    code = "INVALID_PROVIDER_OUTPUT"


class RateLimitedError(AIError):
    """El proveedor rechazó la petición por límite de tasa."""

    message = "The provider rate limit was reached."
    code = "RATE_LIMITED"


class ClarificationRequiredError(AIError):
    """La intención no es unívoca: hay que pedir una elección."""

    message = "The intent is ambiguous and needs an explicit choice."
    code = "CLARIFICATION_REQUIRED"


class ToolNotAllowedError(AIError):
    """La herramienta solicitada no está en la lista permitida."""

    message = "The requested tool is not allowed."
    code = "TOOL_NOT_ALLOWED"


class ToolArgumentError(AIError):
    """Los argumentos de la herramienta no son válidos."""

    message = "The tool arguments were rejected."
    code = "TOOL_ARGUMENT_INVALID"


class PathNotAllowedError(AIError):
    """La ruta queda fuera del alcance permitido."""

    message = "The path is outside the allowed scope."
    code = "PATH_NOT_ALLOWED"


class OperationTimeoutError(AIError):
    """La operación superó su presupuesto de tiempo."""

    message = "The operation exceeded its time budget."
    code = "OPERATION_TIMEOUT"


ServiceResult = CoreServiceResult[T]
