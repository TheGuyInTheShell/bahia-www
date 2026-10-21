"""Cursores opacos para paginación de historial.

El historial es concurrente: el orden estable es ``(created_at, id)`` y el
cursor codifica esa pareja. El cursor no revela IDs de otras workspaces
porque el repository filtra siempre por workspace y por participante.
"""

import base64
import binascii
from datetime import datetime


def encode_cursor(created_at: datetime | None, row_id: int) -> str:
    """Codifica la posición de la última fila devuelta."""
    stamp = created_at.isoformat() if created_at else ""
    raw = f"{stamp}|{row_id}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[datetime | None, int] | None:
    """Decodifica un cursor. Devuelve ``None`` si no hay cursor.

    Un cursor mal formado no es un error de negocio: se trata como el
    inicio del historial, de modo que un cliente con un cursor obsoleto
    sigue recibiendo datos en lugar de un 500.
    """
    if not cursor:
        return None
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        stamp, _, row_id = raw.rpartition("|")
        if not stamp or not row_id.isdigit():
            return None
        parsed = datetime.fromisoformat(stamp)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return None
    return parsed, int(row_id)
