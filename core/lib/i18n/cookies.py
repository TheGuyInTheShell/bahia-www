"""Validated language preference cookie helpers."""

from __future__ import annotations

from fastapi import Response

from .config import I18nConfig


def set_language_cookie(
    response: Response, language: str, config: I18nConfig | None = None
) -> None:
    if config is None:
        from . import get_i18n_runtime

        config = get_i18n_runtime().config
    supported = next((item for item in config.supported_languages if item.lower() == language.replace("_", "-").lower()), None)
    if supported is None:
        raise ValueError(f"Unsupported language: {language}")
    response.set_cookie(
        key=config.cookie_name,
        value=supported,
        max_age=config.cookie_max_age_seconds,
        path="/",
        secure=config.cookie_secure,
        httponly=True,
        samesite="lax",
    )
