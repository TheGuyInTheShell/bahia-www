"""Core request-scoped interface translation support."""

from functools import lru_cache

from .config import I18nConfig, load_i18n_config
from .cookies import set_language_cookie
from .dependencies import (
    get_current_language,
    get_script_translations,
    get_translator,
    i18n_context_processor,
)
from .middleware import I18nMiddleware
from .runtime import I18nRuntime


@lru_cache(maxsize=1)
def get_i18n_runtime() -> I18nRuntime:
    return I18nRuntime(load_i18n_config())


__all__ = [
    "I18nConfig",
    "I18nMiddleware",
    "I18nRuntime",
    "get_current_language",
    "get_i18n_runtime",
    "get_script_translations",
    "get_translator",
    "i18n_context_processor",
    "load_i18n_config",
    "set_language_cookie",
]
