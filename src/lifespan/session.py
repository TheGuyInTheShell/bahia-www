"""
Lifespan wiring para el addon de sesión (session heartbeat).

Instala `SessionRefreshMiddleware` durante `app.init` (hook de lifespan —
NO vía extension/, decisión de arquitectura). El evento `app.init` se emite
dentro de `plugin_lifespan`, cuando la middleware stack de Starlette ya fue
construida: `app.add_middleware()` lanzaría `RuntimeError`. Por eso se
inserta en `app.user_middleware` y se resetea `app.middleware_stack = None`
para que se reconstruya (incluyendo este middleware) en el primer request
HTTP — los requests HTTP llegan después del lifespan, así que es seguro.
"""

from core.lib.hooks.lifespan import on_app_init


@on_app_init
def install_session_refresh_middleware(app):
    """Registra el addon de recuperación de sesión en la stack ASGI."""
    from starlette.middleware import Middleware

    from src.addons.session.middleware import SessionRefreshMiddleware

    if any(
        getattr(m, "cls", None) is SessionRefreshMiddleware
        for m in app.user_middleware
    ):
        return  # idempotente: reloads de uvicorn recrean el app

    app.user_middleware.append(Middleware(SessionRefreshMiddleware))
    app.middleware_stack = None  # rebuild lazy en el próximo __call__
