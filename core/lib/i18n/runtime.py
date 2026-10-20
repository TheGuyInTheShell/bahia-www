"""Request-independent, hot-reloadable translation catalog runtime."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from loguru import logger

from .catalogs import load_catalog
from .config import I18nConfig

_AREA_PREFIXES = {
    "page": "page.",
    "htmx": "htmx.",
    "components": "components.",
    "layout": "layout.",
    "menu": "menu.",
    "scripts": "scripts.",
}
_JSON_CATALOG_FILES = {
    "page": "pages.json",
    "htmx": "htmx.json",
    "components": "components.json",
    "layout": "layout.json",
    "menu": "menu.json",
}


@dataclass(frozen=True, slots=True)
class _CatalogSnapshot:
    signature: tuple[tuple[str, int, int], ...]
    messages: dict[str, str]


class I18nRuntime:
    def __init__(self, config: I18nConfig) -> None:
        self.config = config
        self._catalogs: dict[tuple[str, str], _CatalogSnapshot] = {}
        self._rejected_signatures: dict[
            tuple[str, str], tuple[tuple[str, int, int], ...]
        ] = {}
        self._lock = threading.RLock()

    def normalize_supported(self, value: str | None) -> str | None:
        if not value:
            return None
        normalized = value.strip().replace("_", "-").lower()
        for supported in self.config.supported_languages:
            if supported.lower() == normalized:
                return supported
        return None

    def locale_chain(self, language: str) -> tuple[str, ...]:
        chain: list[str] = []
        normalized = self.normalize_supported(language) or self.config.default_language
        chain.append(normalized)
        if "-" in normalized:
            base = normalized.split("-", 1)[0]
            supported_base = self.normalize_supported(base)
            if supported_base:
                chain.append(supported_base)
        chain.append(self.config.default_language)
        return tuple(dict.fromkeys(chain))

    @staticmethod
    def _infer_area(message_id: str) -> str:
        for area, prefix in _AREA_PREFIXES.items():
            if message_id.startswith(prefix):
                return area
        return "page"

    def _catalog_paths(self, language: str, area: str) -> list[Path]:
        locale_dir = self.config.translations_dir / language
        if self.config.catalog_format == "mo":
            return [locale_dir / area / "messages.mo"]
        if area == "scripts":
            scripts_dir = locale_dir / "scripts"
            return sorted(scripts_dir.rglob("*.json")) if scripts_dir.is_dir() else []
        return [locale_dir / _JSON_CATALOG_FILES[area]]

    def _load_snapshot(self, language: str, area: str) -> dict[str, str] | None:
        if area not in _AREA_PREFIXES:
            return None
        key = (language, area)
        current = self._catalogs.get(key)
        catalog_paths = [path.resolve() for path in self._catalog_paths(language, area)]
        try:
            root = self.config.translations_dir.resolve()
            if any(path != root and root not in path.parents for path in catalog_paths):
                raise ValueError("catalog path escaped translations directory")
            signatures = []
            for path in catalog_paths:
                stat = path.stat()
                signatures.append((str(path.relative_to(root)), stat.st_mtime_ns, stat.st_size))
            signature = tuple(signatures)
        except (OSError, ValueError):
            return current.messages if current else None

        with self._lock:
            current = self._catalogs.get(key)
            if current and current.signature == signature:
                return current.messages
            if self._rejected_signatures.get(key) == signature:
                return current.messages if current else None
            try:
                parsed: dict[str, str] = {}
                for path, (_, mtime_ns, size) in zip(catalog_paths, signature):
                    data = path.read_bytes()
                    after = path.stat()
                    if (after.st_mtime_ns, after.st_size) != (mtime_ns, size):
                        raise RuntimeError(f"catalog changed while reading: {path}")
                    messages = load_catalog(data, self.config.catalog_format)
                    if area == "scripts" and self.config.catalog_format == "json":
                        namespace = ".".join(path.relative_to(root / language / "scripts").with_suffix("").parts)
                        messages = {
                            message_id if message_id.startswith("scripts.") else f"scripts.{namespace}.{message_id}": translation
                            for message_id, translation in messages.items()
                        }
                    parsed.update(messages)
            except Exception as error:
                self._rejected_signatures[key] = signature
                logger.error("Unable to reload i18n catalogs for {}/{}: {}", language, area, error)
                return current.messages if current else None
            self._rejected_signatures.pop(key, None)
            self._catalogs[key] = _CatalogSnapshot(signature, parsed)
            return parsed

    def script_translations(self, language: str) -> dict[str, str]:
        """Merge script messages from default to most-specific locale."""
        messages: dict[str, str] = {}
        for candidate in reversed(self.locale_chain(language)):
            catalog = self._load_snapshot(candidate, "scripts")
            if catalog:
                messages.update(catalog)
        return messages

    def translator(self, language: str) -> Callable[..., str]:
        def translate(message_id: str, fallback: str | None = None, area: str | None = None) -> str:
            domain = area or self._infer_area(message_id)
            for candidate in self.locale_chain(language):
                catalog = self._load_snapshot(candidate, domain)
                if catalog is not None and message_id in catalog:
                    return catalog[message_id]
            return fallback if fallback is not None else message_id

        return translate
