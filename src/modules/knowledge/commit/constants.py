"""Tipos OKF que un commit explícito puede promover a Knowledge."""

from ...documents.constants import CATEGORY_TYPES, PROMOTABLE_CATEGORIES

#: Tipos que pueden terminar en una categoría promocionable de Knowledge.
PROMOTABLE_TYPES = tuple(
    CATEGORY_TYPES[category] for category in PROMOTABLE_CATEGORIES
)
