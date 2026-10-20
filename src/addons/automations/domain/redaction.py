"""Redacción recursiva de secretos antes de persistir (spec 020, security.md).

Un template o un log de ejecución no debe guardar tokens ni credenciales: la
configuración se guarda con las claves sensibles reemplazadas por
`[redacted]`. La lista de claves es corta y explícita a propósito: heurísticas
por comodín producen falsos positivos (p. ej. `secret_count`).
"""

from __future__ import annotations

from typing import Final, cast

from src.addons.automations.domain.types import JsonObject, JsonValue

REDACTED: Final = "[redacted]"

SENSITIVE_KEYS: Final = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "credential",
        "credentials",
        "otp",
        "passwd",
        "password",
        "secret",
        "session",
        "token",
        "x_api_key",
    }
)


def is_sensitive(key: str) -> bool:
    return key.strip().lower() in SENSITIVE_KEYS


def redact(value: JsonValue | object) -> JsonValue:
    """Reemplaza valores sensibles recursivamente, sin mutar la entrada."""
    if isinstance(value, dict):
        return {
            key: REDACTED if is_sensitive(key) else redact(item)
            for key, item in cast(dict[str, JsonValue], value).items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("redact_invalid: value must be a JSON-compatible structure")


def redact_object(value: JsonObject | object) -> JsonObject:
    result = redact(value)
    if not isinstance(result, dict):
        raise ValueError("redact_invalid: object expected")
    return result


__all__ = ["REDACTED", "SENSITIVE_KEYS", "is_sensitive", "redact", "redact_object"]
