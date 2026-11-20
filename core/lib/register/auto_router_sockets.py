from numpy.f2py.auxfuncs import isstring
import inspect
import os
import warnings
from importlib import import_module
from typing import Any, List, Type

from fastapi import FastAPI
from socketio import AsyncServer

from core.lib.decorators.ws import init_sio_decorator
from core.lib.register.websocket import WebSocket
from core.events.types.event import TAction

_IGNORED_DIRECTORIES: frozenset[str] = frozenset({
    "__pycache__",
    ".git",
    ".mypy_cache",
    "node_modules",
    "schemas",
    "services",
    "models",
    "types",
    "utils",
    "middlewares",
    "dependencies",
})

_SOCKET_MODULE_NAME: str = "socket"
_SOCKET_FILE_NAME: str = f"{_SOCKET_MODULE_NAME}.py"


from core.lib.register.exceptions import (
    SocketControllerMissingError,
    SocketFileNotFoundWarning,
)


def _normalize_path_to_module(filesystem_path: str) -> str:
    normalized: str = filesystem_path.replace("\\", "/").rstrip("/")
    return normalized.replace("/", ".")


def _find_socket_classes(module: Any) -> List[Type[WebSocket]]:
    socket_classes: List[Type[WebSocket]] = []

    for _name, obj in inspect.getmembers(module, predicate=inspect.isclass):
        is_socket_subclass: bool = (
            issubclass(obj, WebSocket) and obj is not WebSocket
        )

        if is_socket_subclass:
            socket_classes.append(obj)

    return socket_classes


def auto_router_sockets(
    app: FastAPI,
    sockets_path: str,
    async_mode="asgi",
    cors_allowed_origins=[],
    path="/sio",
    logger=True,
    engineio_logger=True,
    allow_upgrades=True,
) -> FastAPI:
    """Auto-registra manejadores de websockets.

    Escanea recursivamente el directorio en busca de archivos `events.py` que
    contengan clases que hereden de `WebSocket`. 
    Configura el namespace usando el nombre de la carpeta e inicializa el decorador `Sio`.
    """


    module_names = [f for f in os.listdir(sockets_path)]

    namespaces = []

    for module_name in module_names:

        # Only process directories that are not __pycache__
        if not os.path.isdir(os.path.join(sockets_path, module_name)) or module_name == "__pycache__":
            continue

        namespaces.append(f"/{module_name}")

    from core.security.shield.socket import set_socket_server

    sio = AsyncServer(
        async_mode=async_mode,
        cors_allowed_origins=cors_allowed_origins,
        path=path,
        namespaces=namespaces,
        logger=logger,
        engineio_logger=engineio_logger,
        allow_upgrades=allow_upgrades,
    )


    set_socket_server(sio)

    normalized_base_path: str = sockets_path.replace("\\", "/").rstrip("/")

    for current_root, subdirectories, files in os.walk(normalized_base_path):
        subdirectories[:] = [
            directory_name
            for directory_name in subdirectories
            if directory_name not in _IGNORED_DIRECTORIES
        ]

        normalized_root: str = current_root.replace("\\", "/").rstrip("/")

        if _SOCKET_FILE_NAME not in files:
            is_root_directory: bool = normalized_root == normalized_base_path
            if not is_root_directory:
                warnings.warn(
                    SocketFileNotFoundWarning(directory_path=normalized_root),
                    stacklevel=2,
                )
            continue

        folder_name = os.path.basename(normalized_root)
        module_import_path: str = (
            f"{_normalize_path_to_module(normalized_root)}.{_SOCKET_MODULE_NAME}"
        )

        namespace = f"/{folder_name}"

        # Initialize Sio decorator *before* importing the module so that @Sio.on 
        # dynamically picks up the right namespace and sio instance.
        init_sio_decorator(sio=sio, namespace=namespace)

        imported_module: Any = import_module(module_import_path)

        socket_classes: List[Type[WebSocket]] = _find_socket_classes(
            imported_module
        )

        if not socket_classes:
            socket_file_full_path: str = os.path.join(
                normalized_root, _SOCKET_FILE_NAME
            )
            raise SocketControllerMissingError(
                socket_file_path=socket_file_full_path,
                module_path=module_import_path,
            )

        for socket_class in socket_classes:
            # send the sio server instance in the param __init__ WebSocket
            # the namespace need be the name of the folder
            socket_instance = socket_class(sio=sio, module_name=folder_name)

            # ── Shield socket: deny-by-default + guards (spec 013) ──────────
            from core.security.shield.shield import Shield
            from core.security.shield.socket import (
                wrap_socket_handler,
                make_undocumented_guard,
                cleanup_session,
            )

            cls_context: str | None = getattr(socket_class, "__shield_context__", None)
            cls_open: bool = getattr(socket_class, "__shield_open__", False)
            cls_protected = bool(cls_context) and not cls_open
            class_resolver = Shield.get_socket_resolver(cls_context)

            has_guarded_events = False

            for attr_name in dir(socket_instance):
                if attr_name.startswith("_"):
                    continue

                bound_method = getattr(socket_instance, attr_name)

                # Check for Sio event
                ws_event_name = getattr(bound_method, "__ws_event__", None)
                if ws_event_name:
                    specs = getattr(bound_method, "__shield_socket_specs__", [])
                    handler = bound_method

                    if ws_event_name == "disconnect":
                        # Disconnect is a lifecycle hook, not a permissioned
                        # client event. It is composed with session cleanup below.
                        pass
                    elif specs:
                        spec = specs[0]
                        resolver = spec.resolver or class_resolver
                        if resolver is None:
                            raise RuntimeError(
                                f"[sockets] Sin SocketResolverProvider para "
                                f"'{ws_event_name}' en contexto '{cls_context}'."
                            )
                        handler = wrap_socket_handler(
                            bound_method, spec, resolver, sio,
                            namespace, cls_protected,
                        )
                        has_guarded_events = True
                    elif cls_protected:
                        # Deny-by-default: evento definido sin @Shield.socket.
                        handler = make_undocumented_guard(
                            sio, namespace, ws_event_name, cls_context or ""
                        )

                    sio.on(ws_event_name, namespace=namespace)(handler)

                # Check for Channel event
                channel_event_name = getattr(bound_method, "__channel_event__", None)
                if channel_event_name:
                    action: TAction = getattr(bound_method, "__channel_action__", "after")
                    from core.events import ChannelEvent
                    ChannelEvent().subscribe_to(channel_event_name, action, handler=bound_method)

            if cls_protected and has_guarded_events:
                application_disconnect = sio.handlers.get(namespace, {}).get("disconnect")

                async def disconnect_handler(
                    sid,
                    _application_disconnect=application_disconnect,
                    _namespace=namespace,
                ):
                    cleanup_session(_namespace, sid)
                    if _application_disconnect is not None:
                        result = _application_disconnect(sid)
                        if inspect.isawaitable(result):
                            await result

                sio.on("disconnect", namespace=namespace)(disconnect_handler)

            print(
                f"[auto_router_sockets] Registered: "
                f"class='{socket_class.__name__}' "
                f"namespace='{namespace}' "
                f"module='{module_import_path}'"
            )

    # Mount the SocketIO ASGI app onto FastAPI
    from socketio import ASGIApp
    sio_app = ASGIApp(socketio_server=sio,  other_asgi_app=app, socketio_path="/sio/")
    
    # We must mount it at the root of the path provided so FastAPI handles it
    app.mount(path, sio_app)

    app.state.SIO = sio

    return app
