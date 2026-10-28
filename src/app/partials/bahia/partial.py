"""Partial agrupador de la app bahía.

El descubrimiento de partials exige un ``partial.py`` en cada directorio
para descender a sus subdirectorios.
"""

from core.lib.register.partial import Partial


class BahiaPartial(Partial):
    """Agrupador: las rutas viven en los partials de cada vista."""
