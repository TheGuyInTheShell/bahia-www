"""Rutas y contenido de las carpetas de área.

Una carpeta de área existe cuando su ``index.md`` declara el tipo y el
alcance de la categoría. Ese archivo es el contrato que valida el destino
de documentos y promociones.
"""

import json
import re
import unicodedata

from .constants import CATEGORY_TYPES, INDEX_FILENAME

_AREA_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def is_valid_area_slug(slug: str) -> bool:
    """¿El slug es estable, en minúsculas y sin segmentos vacíos?"""
    return bool(slug and _AREA_SLUG_PATTERN.fullmatch(slug))


def area_index_path(category: str, area: str) -> str:
    """Ruta relativa del ``index.md`` de una carpeta de área."""
    return f"{category}/{area}/{INDEX_FILENAME}"


def slugify_title(value: str) -> str:
    """Slug estable y legible a partir del título de un documento."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only).strip("-").lower()
    return slug or "document"


def area_index_content(category: str, title: str, description: str) -> str:
    """Contenido OKF del índice de un área."""
    document_type = CATEGORY_TYPES[category]
    title_scalar = json.dumps(title, ensure_ascii=False)
    description_scalar = json.dumps(description, ensure_ascii=False)
    return (
        "---\n"
        f"type: {document_type}\n"
        f"title: {title_scalar}\n"
        f"description: {description_scalar}\n"
        "---\n"
        "\n"
        f"# {title}\n"
        "\n"
        f"{description}\n"
    )
