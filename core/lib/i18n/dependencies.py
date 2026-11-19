"""FastAPI dependencies and Jinja context integration for request locale."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Request


def get_current_language(request: Request) -> str:
    return str(getattr(request.state, "locale", "es"))


def active_locale(request: Request) -> str:
    """Language active for the person.

    It is the session preference fixed by the i18n middleware, and the
    fallback when the text itself does not reveal the language.
    """
    return str(getattr(request.state, "locale", "") or "")


def get_translator(request: Request) -> Callable[..., str]:
    translator = getattr(request.state, "translator", None)
    if translator is None:
        return lambda message_id, fallback=None, area=None: fallback if fallback is not None else message_id
    return translator


def get_script_translations(request: Request) -> dict[str, str]:
    translations = getattr(request.state, "script_translations", None)
    return translations if isinstance(translations, dict) else {}


def i18n_context_processor(context: dict[str, Any] | Request) -> dict[str, Any]:
    request = context if isinstance(context, Request) else context.get("request")
    if request is None:
        return {
            "current_language": "es",
            "t": lambda message_id, fallback=None, area=None: fallback if fallback is not None else message_id,
            "script_translations": {},
        }
    return {
        "current_language": get_current_language(request),
        "t": get_translator(request),
        "script_translations": get_script_translations(request),
    }
