"""Encrypt sensitive automation values before storing or executing them."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import cast

from cryptography.fernet import Fernet

from core.config.settings import settings
from src.addons.automations.domain.redaction import is_sensitive
from src.addons.automations.domain.types import JsonObject, JsonValue

ENCRYPTED_PREFIX = "enc:"


def _cipher() -> Fernet:
    key = base64.urlsafe_b64encode(
        hashlib.sha256(settings.API_KEY_ENC_SECRET.encode()).digest()
    )
    return Fernet(key)


def _protect(value: JsonValue | object, key: str | None = None) -> JsonValue:
    if key is not None and is_sensitive(key):
        if isinstance(value, str) and value.startswith(ENCRYPTED_PREFIX):
            return value
        payload = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        return ENCRYPTED_PREFIX + _cipher().encrypt(payload).decode()
    if isinstance(value, dict):
        return {
            str(name): _protect(item, str(name))
            for name, item in cast(dict[str, JsonValue], value).items()
        }
    if isinstance(value, list):
        return [_protect(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("secret_invalid: value must be JSON-compatible")


def protect_definition(value: JsonObject | object) -> JsonObject:
    result = _protect(value)
    if not isinstance(result, dict):
        raise ValueError("secret_invalid: object expected")
    return cast(JsonObject, result)


def _restore(value: JsonValue | object, key: str | None = None) -> JsonValue:
    if key is not None and is_sensitive(key) and isinstance(value, str):
        if value.startswith(ENCRYPTED_PREFIX):
            raw = _cipher().decrypt(value[len(ENCRYPTED_PREFIX) :].encode())
            return cast(JsonValue, json.loads(raw.decode()))
        return value
    if isinstance(value, dict):
        return {
            str(name): _restore(item, str(name))
            for name, item in cast(dict[str, JsonValue], value).items()
        }
    if isinstance(value, list):
        return [_restore(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("secret_invalid: value must be JSON-compatible")


def restore_definition(value: JsonObject | object) -> JsonObject:
    result = _restore(value)
    if not isinstance(result, dict):
        raise ValueError("secret_invalid: object expected")
    return cast(JsonObject, result)


__all__ = ["ENCRYPTED_PREFIX", "protect_definition", "restore_definition"]
