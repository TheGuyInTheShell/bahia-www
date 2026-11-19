"""Assets compartidos que el shell del panel espera en cada página."""

from core.services.ui.enqueue_css import CssSite, Style, enqueue_css
from core.services.ui.enqueue_js import Script, Site, enqueue_js
from typing import Any, Callable, TypeVar, cast

F = TypeVar("F", bound=Callable[..., Any])


def page_assets(handler: F) -> F:
    """Inyecta desde Python los assets compartidos de cualquier vista Bahía.

    El layout no declara CSS ni scripts: si una vista necesita algo en el
    `<head>`, se añade aquí o con otro decorador de assets.
    """
    handler = cast(
        F,
        enqueue_css(
            css_tag=str(
                Style(href="/app-static/css/app.css", type="text/css", media="all")
            ),
            position=CssSite.HEAD,
        )(handler),
    )
    handler = cast(
        F,
        enqueue_js(
            js_tag=str(Script(src="/app-static/ts/icons.js", type="module", defer=True)),
            position=Site.HEAD,
        )(handler),
    )
    handler = cast(
        F,
        enqueue_js(
            js_tag=str(
                Script(src="/app-static/ts/includes/toast.js", type="module", defer=True)
            ),
            position=Site.HEAD,
        )(handler),
    )
    return cast(
        F,
        enqueue_js(
            js_tag=str(Script(src="/app-static/ts/index.js", type="module", defer=True)),
            position=Site.BODY_AFTER,
        )(handler),
    )