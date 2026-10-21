"""Utilidades compartidas de la capa API.

No es un directorio de controllers: el auto-router lo ignora. Aquí viven
las piezas que usan varias superficies de API —el sobre de error del
contrato y la resolución del usuario autenticado—.
"""

from .auth import active_locale, correlation_id, current_user_id, extract_token
from .errors import api_error, status_for_code

__all__ = [
    "active_locale",
    "api_error",
    "correlation_id",
    "current_user_id",
    "extract_token",
    "status_for_code",
]
