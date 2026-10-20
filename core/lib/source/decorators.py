"""
Decoradores `Source.apis`, `Source.pages` y `Source.partials`.

Inyectan los singletons de registro de rutas en la instancia del controlador,
siguiendo el mismo patrón de `@Services` / `@Repositories`.

Uso::

    from core.lib.source import Source, Apis, Pages, Partials

    @Source.apis
    @Source.pages
    @Source.partials
    class BinanceMonitorPartial(Partial):
        Apis: Apis
        Pages: Pages
        Partials: Partials
"""

from __future__ import annotations

import functools
from typing import Any, TypeVar

from core.lib.source.registry import Apis, Pages, Partials

T = TypeVar("T", bound=type)


def _inject_singleton(attr_name: str, singleton_cls: type) -> Any:
    """Fábrica de decoradores que inyectan un singleton en ``self.<attr_name>``."""

    def decorator(cls: T) -> T:
        original_init = getattr(cls, "__init__", object.__init__)

        @functools.wraps(original_init)
        def new_init(self: Any, *args: Any, **kwargs: Any) -> None:
            if original_init is not object.__init__:
                original_init(self, *args, **kwargs)
            # Llama al singleton (siempre devuelve la misma instancia)
            setattr(self, attr_name, singleton_cls())

        setattr(cls, "__init__", new_init)
        return cls

    return decorator


class Source:
    """Namespace de decoradores de inyección de registros de rutas.

    Cada decorador añade el singleton correspondiente al atributo de instancia
    del controlador, permitiendo inspeccionar las rutas registradas en runtime.

    Ejemplo::

        @Source.apis
        @Source.pages
        @Source.partials
        class MyPartial(Partial):
            Apis: Apis
            Pages: Pages
            Partials: Partials

            async def handler(self, request: Request):
                all_api_routes = self.Apis.all()
                binance_pages = self.Pages.by_prefix("/binance")
    """

    #: Inyecta ``self.Apis`` — singleton con todas las rutas de API.
    apis = staticmethod(_inject_singleton("Apis", Apis))

    #: Inyecta ``self.Pages`` — singleton con todas las rutas de páginas.
    pages = staticmethod(_inject_singleton("Pages", Pages))

    #: Inyecta ``self.Partials`` — singleton con todas las rutas de partials.
    partials = staticmethod(_inject_singleton("Partials", Partials))
