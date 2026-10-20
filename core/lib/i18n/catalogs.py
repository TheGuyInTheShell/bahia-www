"""Readers for supported translation catalog formats."""

from __future__ import annotations

import gettext
import io
import json


def load_json_catalog(data: bytes) -> dict[str, str]:
    """Parse a flat UTF-8 JSON catalog whose values are translated strings."""
    catalog = json.loads(data.decode("utf-8"))
    if not isinstance(catalog, dict) or any(
        not isinstance(message_id, str) or not isinstance(translation, str)
        for message_id, translation in catalog.items()
    ):
        raise ValueError("JSON catalog must be an object of string keys and values")
    return catalog


def load_mo_catalog(data: bytes) -> dict[str, str]:
    """Read singular gettext messages from a compiled MO catalog."""
    catalog = gettext.GNUTranslations(io.BytesIO(data))._catalog
    return {
        message_id: translation
        for message_id, translation in catalog.items()
        if isinstance(message_id, str) and isinstance(translation, str)
    }


def load_catalog(data: bytes, catalog_format: str) -> dict[str, str]:
    if catalog_format == "json":
        return load_json_catalog(data)
    if catalog_format == "mo":
        return load_mo_catalog(data)
    raise ValueError(f"Unsupported translation catalog format: {catalog_format}")
