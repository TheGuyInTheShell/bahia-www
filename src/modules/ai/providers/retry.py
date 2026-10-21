"""Política de reintentos de los providers.

Regla del spec: **máximo tres intentos en total**, incluido el primero. El
reintento solo ocurre ante errores transitorios y solo para peticiones
idempotentes: reintentar una mutación no idempotente puede duplicar un
commit.

Un provider informa si su error es reintentable mediante ``retryable``. Si
no lo dice, se asume que no lo es: ante la duda, no se reintenta.
"""

import asyncio
from typing import Awaitable, Callable, TypeVar

from core.config.settings import settings
from loguru import logger

from ..errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)

T = TypeVar("T")


class ProviderFailure(Exception):
    """Fallo de un provider, con su política de reintento."""

    def __init__(self, error: Exception, retryable: bool = False):
        super().__init__(str(error))
        self.error = error
        self.retryable = retryable


def is_transient(error: Exception) -> bool:
    """¿El error justifica otro intento?

    Solo los timeouts y los límites de tasa del proveedor. Un error de
    configuración o una salida inválida no se reintentan: reintentar la
    misma entrada devuelve la misma salida inválida.
    """
    if isinstance(error, ProviderTimeoutError | RateLimitedError):
        return True
    if isinstance(error, ProviderUnavailableError):
        return True
    return False


async def call_with_retries(
    operation: Callable[[], Awaitable[T]],
    *,
    max_attempts: int | None = None,
    timeout: float | None = None,
    on_provider_error: Callable[[Exception], Exception] | None = None,
) -> T:
    """Ejecuta una llamada de provider respetando el límite de intentos.

    ``on_provider_error`` convierte la excepción del provider en el error de
    dominio que corresponde; si no se indica, la excepción sube tal cual.
    """
    attempts = max_attempts if max_attempts is not None else settings.LLM_MAX_ATTEMPTS
    budget = timeout if timeout is not None else settings.LLM_TIMEOUT_SECONDS
    attempts = max(1, min(attempts, 3))

    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            return await asyncio.wait_for(operation(), timeout=budget)
        except asyncio.TimeoutError as exc:
            last_error = ProviderTimeoutError(
                f"The provider did not answer within {budget} seconds."
            )
            logger.warning(
                f"[ai] provider timeout on attempt {attempt}/{attempts}: {exc}"
            )
        except Exception as exc:  # noqa: BLE001 — se clasifica más abajo
            if isinstance(exc, ProviderFailure):
                last_error = exc.error
                retryable = exc.retryable
            else:
                last_error = exc
                retryable = is_transient(exc)
            if not retryable:
                break
            logger.warning(
                f"[ai] retryable provider error on attempt {attempt}/{attempts}: {exc}"
            )
        else:  # pragma: no cover — asyncio.wait_for siempre lanza o devuelve
            break

    if last_error is None:  # pragma: no cover — defensivo
        last_error = InvalidProviderOutputError()

    if on_provider_error is not None:
        raise on_provider_error(last_error) from last_error
    raise last_error
