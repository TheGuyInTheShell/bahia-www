"""Rutas del mapeo entre el JSON del modelo y el esquema del sistema.

Una ruta se escribe con puntos y usa el índice para las listas:
``result.document.markdown`` o ``items.0.text``. El mapeo solo puede
apuntar a los campos que el contrato del sistema declara.
"""

from typing import Any

#: Campos del contrato que el mapeo puede resolver.
SYSTEM_MAPPING_FIELDS = ("document",)


class MappingError(ValueError):
    """Una ruta de mapeo no es válida."""


def validate_path(path: str) -> str:
    """Devuelve la ruta normalizada o falla si tiene segmentos vacíos."""
    value = path.strip()
    if not value:
        raise MappingError("La ruta no puede estar vacía.")
    segments = value.split(".")
    if any(not segment.strip() for segment in segments):
        raise MappingError("La ruta no puede tener segmentos vacíos.")
    return value


def resolve_path(payload: Any, path: str) -> Any:
    """Resuelve una ruta sobre un JSON; ``None`` si no existe."""
    current = payload
    for segment in validate_path(path).split("."):
        if isinstance(current, list):
            if not segment.isdigit():
                return None
            index = int(segment)
            if index >= len(current):
                return None
            current = current[index]
        elif isinstance(current, dict):
            if segment not in current:
                return None
            current = current[segment]
        else:
            return None
    return current
