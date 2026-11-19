from typing import TypeVar, Optional, Mapping, Any, Callable, cast, Coroutine
import functools
import traceback
from loguru import logger
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")
R = TypeVar("R")  # Generic for the return type of the decorated function


class BaseError(Exception):
    """Base exception for all system errors.

    Each concrete subclass owns its HTTP status: ``status_code`` is declared
    on the class that defines the error, and the HTTP layer only forwards it.
    """

    message = "An unexpected error occurred."
    code = "SYSTEM_ERROR"
    status_code = 400

    def __init__(self, message: str | None = None, code: str | None = None):
        if message:
            self.message = message
        if code:
            self.code = code
        super().__init__(self.message)

    def to_http_exception(
        self, status_code: int | None = None, headers: Mapping[str, str] | None = None
    ):
        return HTTPException(status_code or self.status_code, {
            "message": self.message,
            "code": self.code
        }, headers)


class SystemError(BaseError):
    """Unexpected failure with no recoverable action for the caller."""

    message = "An unexpected system error occurred."
    code = "SYSTEM_ERROR"
    status_code = 500


# Type alias for the methodology (Value, Error)
ServiceResult = tuple[Optional[T], Optional[BaseError]]


def handle_service_errors(
    func: Callable[..., Coroutine[Any, Any, ServiceResult[R]]],
) -> Callable[..., Coroutine[Any, Any, ServiceResult[R]]]:
    """
    Decorator to apply the (Value, Error) methodology.
    Catches all exceptions and returns them as the second element of a tuple.
    """

    @functools.wraps(func)
    async def wrapper(*args, **kwargs) -> ServiceResult[R]:
        try:
            result = await func(*args, **kwargs)
            # Prevent double wrapping if the method manually returned a tuple
            if isinstance(result, tuple) and len(result) == 2:
                if result[1] is None or isinstance(result[1], BaseError):
                    return result  # Already a ServiceResult
            return cast(R, result), None
        except BaseError as e:
            # Known domain errors
            import inspect

            # `isinstance`, not `hasattr(arg, "rollback")`: `args[0]` is `self`,
            # and a service may have a *business* method named `rollback`
            # (`AutomationService.rollback`). The duck-type matched that one
            # first, called it with no arguments, and — because this handler
            # lives in the recovery path — its own `except Exception` branch
            # called it again. Each failure chained another TypeError onto the
            # previous one: ~150 nested handler invocations and ERROR lines per
            # failing call, and the session it was meant to roll back never was.
            for arg in list(args) + list(kwargs.values()):
                if isinstance(arg, AsyncSession):
                    try:
                        res = arg.rollback()
                        if inspect.isawaitable(res):
                            await res
                    except Exception:
                        pass
                    break
            return None, e
        except Exception as e:
            # Unexpected errors
            method_name = getattr(func, "__name__", "unknown")
            class_name = args[0].__class__.__name__ if args else "Unknown"
            logger.error(f"Unexpected error in {class_name}.{method_name}: {str(e)}")
            logger.debug(traceback.format_exc())

            # Try to rollback any active database session
            import inspect

            for arg in list(args) + list(kwargs.values()):
                if isinstance(arg, AsyncSession):
                    try:
                        res = arg.rollback()
                        if inspect.isawaitable(res):
                            await res
                    except Exception:
                        pass
                    break

            return None, SystemError(f"System error in {method_name}: {str(e)}")

    return wrapper


def handle_sync_errors(
    func: Callable[..., ServiceResult[R]],
) -> Callable[..., ServiceResult[R]]:
    """
    Sync version of the (Value, Error) methodology decorator.
    """

    @functools.wraps(func)
    def wrapper(*args, **kwargs) -> ServiceResult[R]:
        try:
            result = func(*args, **kwargs)
            if isinstance(result, tuple) and len(result) == 2:
                if result[1] is None or isinstance(result[1], BaseError):
                    return result
            return cast(R, result), None
        except BaseError as e:
            for arg in list(args) + list(kwargs.values()):
                if isinstance(arg, AsyncSession):
                    try:
                        arg.rollback()
                    except Exception:
                        pass
                    break
            return None, e
        except Exception as e:
            method_name = getattr(func, "__name__", "unknown")
            class_name = args[0].__class__.__name__ if args else "Unknown"
            logger.error(f"Unexpected error in {class_name}.{method_name}: {str(e)}")

            for arg in list(args) + list(kwargs.values()):
                if isinstance(arg, AsyncSession):
                    try:
                        arg.rollback()
                    except Exception:
                        pass
                    break

            return None, SystemError(f"System error in {method_name}: {str(e)}")

    return wrapper
