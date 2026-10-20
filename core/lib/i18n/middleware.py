"""Resolve request locales and optionally redirect initial document visits."""

from __future__ import annotations

from ipaddress import ip_address, ip_network
from typing import Any

from fastapi import Request
from fastapi.responses import RedirectResponse
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from .config import I18nConfig
from .cookies import set_language_cookie
from .runtime import I18nRuntime


class I18nMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, runtime: I18nRuntime) -> None:
        super().__init__(app)
        self.runtime = runtime
        self._geoip_reader: Any = None
        self._geoip_warning_emitted = False

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        config = self.runtime.config
        cookie_language = self.runtime.normalize_supported(request.cookies.get(config.cookie_name))
        detected_language = None if cookie_language else self._detect_language(request)
        language = cookie_language or detected_language or config.default_language
        request.state.locale = language
        request.state.locale_source = "cookie" if cookie_language else "detection" if detected_language else "default"
        request.state.translator = self.runtime.translator(language)
        request.state.script_translations = self.runtime.script_translations(language)

        if self._should_redirect(request, cookie_language, detected_language):
            target = request.url.path
            if request.url.query:
                target = f"{target}?{request.url.query}"
            response = RedirectResponse(url=target, status_code=307)
            set_language_cookie(response, language, config)
            return response

        return await call_next(request)

    def _should_redirect(self, request: Request, cookie_language: str | None, detected: str | None) -> bool:
        if not self.runtime.config.redirect or cookie_language or not detected:
            return False
        if request.method != "GET" or request.url.path.startswith(("/api/", "/partials/", "/app-static/", "/ws")):
            return False
        if request.headers.get("HX-Request", "").lower() == "true":
            return False
        return "text/html" in request.headers.get("accept", "")

    def _detect_language(self, request: Request) -> str | None:
        config = self.runtime.config
        if config.detection_strategy == "accept_language":
            return self._from_accept_language(request.headers.get("accept-language", ""))
        if config.detection_strategy == "geoip":
            return self._from_geoip(request, config)
        return None

    def _from_accept_language(self, header: str) -> str | None:
        choices: list[tuple[float, str]] = []
        for item in header.split(","):
            parts = item.strip().split(";")
            quality = 1.0
            if len(parts) > 1 and parts[1].strip().startswith("q="):
                try:
                    quality = float(parts[1].strip()[2:])
                except ValueError:
                    quality = 0
                if not 0 <= quality <= 1:
                    quality = 0
            language = self.runtime.normalize_supported(parts[0])
            if language is None and "-" in parts[0]:
                language = self.runtime.normalize_supported(parts[0].split("-", 1)[0])
            if language and quality > 0:
                choices.append((quality, language))
        return max(choices, default=(0, ""))[1] or None

    def _from_geoip(self, request: Request, config: I18nConfig) -> str | None:
        if not config.geoip_database or not config.country_languages:
            self._warn_geoip_once("GeoIP detection needs a local database and country mapping")
            return None
        client_ip = self._client_ip(request, config)
        if client_ip is None:
            return None
        try:
            if self._geoip_reader is None:
                import maxminddb

                self._geoip_reader = maxminddb.open_database(str(config.geoip_database))
            record = self._geoip_reader.get(client_ip)
            country = (record or {}).get("country", {}).get("iso_code")
            language = self.runtime.normalize_supported(config.country_languages.get(country or ""))
            if language is None:
                self._warn_geoip_once(f"GeoIP country {country or 'unknown'} has no supported language mapping")
            return language
        except Exception as error:
            self._warn_geoip_once(f"GeoIP locale detection unavailable; using fallback: {error}")
            return None

    def _warn_geoip_once(self, message: str) -> None:
        if not self._geoip_warning_emitted:
            logger.warning(message)
            self._geoip_warning_emitted = True

    @staticmethod
    def _client_ip(request: Request, config: I18nConfig) -> str | None:
        peer = request.client.host if request.client else ""
        candidate = peer
        try:
            peer_ip = ip_address(peer)
        except ValueError:
            return None
        trusted = False
        for network in config.trusted_proxies:
            try:
                if peer_ip in ip_network(network, strict=False):
                    trusted = True
                    break
            except ValueError:
                logger.warning("Ignoring invalid trusted proxy network: {}", network)
        forwarded = request.headers.get("x-forwarded-for") if trusted else None
        if forwarded:
            candidate = forwarded.split(",", 1)[0].strip()
        try:
            return str(ip_address(candidate))
        except ValueError:
            return None
