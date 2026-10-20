"""Wrapper de fastapi_injectable con ciclo de vida seguro bajo concurrencia.

Dos problemas de la configuración por defecto (`use_cache=True`):

1. `fastapi_injectable.cache.dependency_cache` es un dict GLOBAL del proceso:
   la primera resolución de `Depends(get_async_db)` guarda la sesión y TODAS
   las llamadas posteriores reutilizan esa única AsyncSession hasta shutdown.
   Bajo concurrencia real (scheduler + pipeline + login simultáneo):
       InvalidRequestError: This session is provisioning a new connection;
       concurrent operations are not permitted

2. Los exit-stacks viven en un WeakKeyDictionary por callable que solo se
   cierra al apagar → aunque se desactive el cache, las sesiones retienen
   conexiones del pool hasta shutdown (leak estructural).

Solución aquí:
    * `use_cache=False` → cada llamada resuelve su propia sesión fresca.
    * Refcount por callable: al llegar a 0 llamadas vivas se hace
      `cleanup_stack(target)`, cerrando los generadores diferidos
      (get_async_db hace rollback+close → la conexión vuelve al pool).
"""

import asyncio
import inspect
from collections.abc import Callable
from typing import Any

from fastapi_injectable import injectable as _fastapi_injectable
from fastapi_injectable.async_exit_stack import async_exit_stack_manager

_live_calls: dict[Callable[..., Any], int] = {}
_count_lock = asyncio.Lock()


def injectable(func: Callable[..., Any] | None = None, /, **kwargs: Any):
    """@injectable con use_cache=False y cierre de sesión al terminar."""
    kwargs.setdefault("use_cache", False)
    if func is not None:
        return _with_session_lifecycle(_fastapi_injectable(func, **kwargs), func)

    def factory(f: Callable[..., Any]) -> Callable[..., Any]:
        return _with_session_lifecycle(_fastapi_injectable(f, **kwargs), f)

    return factory


def _with_session_lifecycle(wrapped: Callable[..., Any], target: Callable[..., Any]) -> Callable[..., Any]:
    """Añade refcount de llamadas vivas y cleanup del stack al llegar a cero."""
    if not inspect.iscoroutinefunction(wrapped):
        return wrapped

    import functools

    @functools.wraps(wrapped)
    async def lifecycle_wrapper(*args: Any, **kwargs: Any) -> Any:
        async with _count_lock:
            _live_calls[target] = _live_calls.get(target, 0) + 1
        try:
            return await wrapped(*args, **kwargs)
        finally:
            cleanup = False
            async with _count_lock:
                remaining = _live_calls.get(target, 0) - 1
                if remaining <= 0:
                    _live_calls.pop(target, None)
                    cleanup = True
                else:
                    _live_calls[target] = remaining
            if cleanup:
                await async_exit_stack_manager.cleanup_stack(
                    target, raise_exception=False
                )

    return lifecycle_wrapper
