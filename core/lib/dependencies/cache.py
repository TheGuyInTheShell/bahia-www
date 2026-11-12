"""
FastAPI dependency to inject the active CacheProvider from app.state.CACHE.

Usage in any route:

    from core.lib.dependencies.cache import get_cache, CacheDep

    @router.get("/items")
    async def list_items(cache: CacheDep):
        ...
"""

import logging
from typing import Annotated

from fastapi import Depends, FastAPI, Request

from core.lib.base.cache_provider import CacheProvider, NoOpCacheProvider


logger = logging.getLogger(__name__)

CACHE_UNAVAILABLE_MESSAGE = (
    "[Cache] No hay proveedor de caché; caché desconectada. "
    "Continuando sin caché."
)


def install_no_op_cache(app: FastAPI) -> CacheProvider:
    """Ensure an app has a cache provider, using the no-op provider as fallback."""
    cache: CacheProvider | None = getattr(app.state, "CACHE", None)
    if cache is None:
        cache = NoOpCacheProvider()
        app.state.CACHE = cache
    return cache


def warn_cache_unavailable() -> None:
    logger.warning(CACHE_UNAVAILABLE_MESSAGE)


async def get_cache(request: Request) -> CacheProvider:
    """
    Extract the CacheProvider instance from the application state.
    Installs a no-op provider when no cache driver has been registered.
    """
    cache: CacheProvider | None = getattr(request.app.state, "CACHE", None)
    if cache is None:
        cache = install_no_op_cache(request.app)
        warn_cache_unavailable()
    return cache


CacheDep = Annotated[CacheProvider, Depends(get_cache)]
