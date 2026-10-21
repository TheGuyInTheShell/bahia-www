"""Reloj del dominio.

``datetime.utcnow()`` está obsoleto en Python 3.12 y la base guarda marcas
de tiempo naive en UTC. Este helper devuelve UTC naive sin el aviso.
"""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Instante actual en UTC, sin zona horaria."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
