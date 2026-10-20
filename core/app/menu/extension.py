"""Registro genérico de extensiones de menú para addons.

Un addon declara su entrada de menú con el decorador `register_app_menu` al
importarse. El `MenuService` fusiona las extensiones registradas sobre el árbol
estático de `MenuShields` y las filtra con los mismos permisos de Shield.

El núcleo no conoce ningún addon concreto: solo el contrato.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class MenuExtension:
    slug: str
    label: str
    icon: str
    permission: str
    route: str
    order: int = 100
    summary: str = ""

    def to_node(self) -> dict[str, Any]:
        meta: list[dict[str, str]] = [
            {"key": "icon", "value": self.icon},
            {"key": "route", "value": self.route},
            {"key": "name", "value": self.label},
            {"key": "permission", "value": self.permission},
            {"key": "order", "value": str(self.order)},
            {"key": "summary", "value": self.summary},
        ]
        return {
            "name": self.slug,
            "description": self.label,
            "meta": meta,
            "children": {
                self.permission: {
                    "name": self.permission,
                    "description": self.label,
                    "meta": [
                        {"key": "icon", "value": self.icon},
                        {"key": "route", "value": self.route},
                        {"key": "name", "value": self.label},
                    ],
                }
            },
        }


_EXTENSIONS: dict[str, MenuExtension] = {}


def register_menu_extension(extension: MenuExtension) -> None:
    if not extension.slug:
        raise ValueError("menu_extension_invalid: slug must be non-empty")
    if extension.slug in _EXTENSIONS:
        raise ValueError(f"menu_extension_duplicate: {extension.slug}")
    _EXTENSIONS[extension.slug] = extension


def get_menu_extensions() -> list[MenuExtension]:
    return sorted(_EXTENSIONS.values(), key=lambda item: (item.order, item.slug))


def get_menu_extension(slug: str) -> MenuExtension | None:
    return _EXTENSIONS.get(slug)


def clear_menu_extensions() -> None:
    _EXTENSIONS.clear()


def merge_menu_extensions(tree: dict[str, Any]) -> dict[str, Any]:
    """Devuelve una copia del árbol con las extensiones como hojas de raíz."""
    merged = copy.deepcopy(tree)
    for extension in get_menu_extensions():
        if extension.slug not in merged:
            merged[extension.slug] = extension.to_node()
    return merged


def register_app_menu(
    *,
    slug: str,
    label: str,
    icon: str,
    permission: str,
    route: str,
    order: int = 100,
    summary: str = "",
) -> Callable[[type[T]], type[T]]:
    """Declara la entrada de menú del addon en el registro de extensiones.

    El permiso lo declara el controller del addon con `@Shield.need(type="ui")`
    para que `Shield.scan` lo sincronice; aquí solo se referencia el nombre.
    """

    def decorator(target: type[T]) -> type[T]:
        register_menu_extension(
            MenuExtension(
                slug=slug,
                label=label,
                icon=icon,
                permission=permission,
                route=route,
                order=order,
                summary=summary,
            )
        )
        setattr(target, "__menu_extension__", _EXTENSIONS[slug])
        return target

    return decorator


__all__ = [
    "MenuExtension",
    "clear_menu_extensions",
    "get_menu_extension",
    "get_menu_extensions",
    "merge_menu_extensions",
    "register_app_menu",
    "register_menu_extension",
]
