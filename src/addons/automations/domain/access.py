"""Matriz de capacidades por nivel de acceso compartido.

El owner no pasa por aquí: tiene todas las capacidades por definición. El
service traduce `AccessLevel` a capacidades y decide; los controllers nunca
consultan esta tabla directamente.
"""

from __future__ import annotations

from src.addons.automations.domain.types import AccessLevel

CAPABILITIES: dict[AccessLevel, frozenset[str]] = {
    "viewer": frozenset({"read"}),
    "runner": frozenset({"read", "test"}),
    "editor": frozenset({"read", "test", "update"}),
    "manager": frozenset(
        {"read", "test", "update", "publish", "live", "manage_access"}
    ),
}

OWNER_CAPABILITIES: frozenset[str] = frozenset(
    {"read", "test", "update", "publish", "live", "manage_access"}
)


def can(access_level: AccessLevel | None, capability: str) -> bool:
    """Indica si un nivel concreto concede una capacidad."""
    if access_level is None:
        return False
    return capability in CAPABILITIES[access_level]


__all__ = ["CAPABILITIES", "OWNER_CAPABILITIES", "can"]
