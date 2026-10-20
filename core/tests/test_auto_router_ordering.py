"""Orden de registro de rutas en los auto-routers.

Starlette matchea en orden de registro, y los decoradores se recorren con
`dir()`, que es alfabético. Un método cuyo nombre ordena antes puede
 registrar una ruta con `{param}` y sombrear una ruta literal hermana: el
 404/422 aparece en la literal, no en la dinámica.
"""

import pytest

import importlib

from core.lib.decorators.http_methods import Get, Post
from core.lib.register.template import Template

# El paquete reexporta con el mismo nombre a la función pública, así que
# `from core.lib.register import auto_router_api` devuelve la función, no el
# módulo. Hay que resolverlo por importlib para llegar al módulo.
auto_router_api = importlib.import_module("core.lib.register.auto_router_api")
auto_router_templates = importlib.import_module("core.lib.register.auto_router_templates")
auto_router_partials = importlib.import_module("core.lib.register.auto_router_partials")


class _OrderController:
    """`get_by_id` ordena antes que `list_items`: sin fix, la literal se pierde."""

    @Get("/{item_id}")
    def get_by_id(self, item_id: str) -> None: ...

    @Get("/items")
    def list_items(self) -> None: ...

    @Post("/{item_id}/tags")
    def tag(self, item_id: str) -> None: ...

    @Post("/items/bulk")
    def bulk(self) -> None: ...


def _paths(definitions) -> list[str]:
    out: list[str] = []
    for definition in definitions:
        paths = definition.route_path
        out.extend(paths if isinstance(paths, list) else [paths])
    return out


def test_api_router_registers_literal_routes_first() -> None:
    paths = _paths(auto_router_api._extract_route_definitions(_OrderController))

    assert paths.index("/items") < paths.index("/{item_id}")
    assert paths.index("/items/bulk") < paths.index("/{item_id}/tags")


def test_template_router_registers_literal_routes_first() -> None:
    class _OrderTemplate(Template):
        @Get("/{item_id}")
        def get_by_id(self, item_id: str) -> None: ...

        @Get("/items")
        def list_items(self) -> None: ...

    paths = _paths(auto_router_templates._extract_route_definitions(_OrderTemplate))

    assert paths.index("/items") < paths.index("/{item_id}")


def test_partial_router_registers_literal_routes_first() -> None:
    class _OrderPartial(Template):
        @Get("/{item_id}")
        def get_by_id(self, item_id: str) -> None: ...

        @Get("/items")
        def list_items(self) -> None: ...

    paths = _paths(auto_router_partials._extract_route_definitions(_OrderPartial))

    assert paths.index("/items") < paths.index("/{item_id}")
