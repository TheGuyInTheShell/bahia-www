"""Validated runtime configuration for interface translations."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from core.config.settings import settings

_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_AREAS = frozenset({"page", "htmx", "components", "layout", "menu", "scripts"})
_FORMATS = frozenset({"json", "mo"})


@dataclass(frozen=True, slots=True)
class I18nConfig:
    default_language: str
    supported_languages: tuple[str, ...]
    detection_strategy: str
    redirect: bool
    geoip_database: Path | None
    country_languages: Mapping[str, str]
    trusted_proxies: tuple[str, ...]
    cookie_name: str
    cookie_max_age_seconds: int
    cookie_secure: bool
    translations_dir: Path
    catalog_format: str


def _normalize_locale(value: str) -> str:
    parts = value.replace("_", "-").split("-")
    return "-".join([parts[0].lower(), *(p.upper() if len(p) == 2 else p for p in parts[1:])])


def load_i18n_config(path: str | Path = "src/i18n.json") -> I18nConfig:
    manifest_path = Path(path).resolve()
    try:
        raw: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot load i18n manifest {manifest_path}: {error}") from error
    if not isinstance(raw, dict):
        raise ValueError("i18n manifest root must be an object")

    default = raw.get("default_language")
    languages = raw.get("supported_languages")
    if not isinstance(default, str) or not isinstance(languages, list) or not languages:
        raise ValueError("i18n requires default_language and a non-empty supported_languages list")
    if any(not isinstance(item, str) or not _LOCALE_RE.fullmatch(item) for item in languages):
        raise ValueError("supported_languages contains an invalid locale tag")
    normalized_languages = tuple(dict.fromkeys(_normalize_locale(item) for item in languages))
    normalized_default = _normalize_locale(default)
    if normalized_default not in normalized_languages:
        raise ValueError("default_language must be included in supported_languages")

    catalog_format = raw.get("format", "json")
    if not isinstance(catalog_format, str) or catalog_format not in _FORMATS:
        raise ValueError("format must be json or mo")
    detection = raw.get("detection", {})
    cookie = raw.get("cookie", {})
    if not isinstance(detection, dict) or not isinstance(cookie, dict):
        raise ValueError("detection and cookie must be objects")
    strategy = detection.get("strategy", "default")
    if strategy not in {"default", "accept_language", "geoip"}:
        raise ValueError("detection.strategy must be default, accept_language, or geoip")
    redirect = detection.get("redirect", False)
    if not isinstance(redirect, bool):
        raise ValueError("detection.redirect must be a boolean")
    max_age = cookie.get("max_age_seconds", 31_536_000)
    if not isinstance(max_age, int) or isinstance(max_age, bool) or max_age <= 0:
        raise ValueError("cookie.max_age_seconds must be a positive integer")

    country_map = detection.get("country_languages", {})
    if not isinstance(country_map, dict):
        raise ValueError("detection.country_languages must be an object")
    normalized_country_map = {str(key).upper(): _normalize_locale(str(value)) for key, value in country_map.items()}
    if any(language not in normalized_languages for language in normalized_country_map.values()):
        raise ValueError("detection.country_languages contains an unsupported locale")

    translations_dir = Path(raw.get("translations_dir", "src/app/translates")).resolve()
    geoip_value = detection.get("geoip_database")
    geoip_path = Path(geoip_value).resolve() if isinstance(geoip_value, str) else None
    if strategy == "geoip" and not geoip_path:
        raise ValueError("detection.geoip_database is required when strategy is geoip")
    cookie_name = cookie.get("name", "language")
    if not isinstance(cookie_name, str) or not cookie_name or any(ch in cookie_name for ch in " ;,\r\n\t"):
        raise ValueError("cookie.name is invalid")
    cookie_secure = cookie.get("secure", settings.COOKIE_SECURE)
    if not isinstance(cookie_secure, bool):
        raise ValueError("cookie.secure must be a boolean")
    trusted_proxies = detection.get("trusted_proxies", [])
    if not isinstance(trusted_proxies, list) or any(not isinstance(item, str) for item in trusted_proxies):
        raise ValueError("detection.trusted_proxies must be a list of IP networks")

    return I18nConfig(
        default_language=normalized_default,
        supported_languages=normalized_languages,
        detection_strategy=strategy,
        redirect=redirect,
        geoip_database=geoip_path,
        country_languages=normalized_country_map,
        trusted_proxies=tuple(trusted_proxies),
        cookie_name=cookie_name,
        cookie_max_age_seconds=max_age,
        cookie_secure=cookie_secure,
        translations_dir=translations_dir,
        catalog_format=catalog_format,
    )


AREAS = _AREAS
