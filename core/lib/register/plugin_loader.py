import importlib.util
import importlib.machinery
import inspect
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, List
from core.events import ChannelEvent

from fastapi import FastAPI

logger = logging.getLogger("uvicorn.error")

from core.lib.base.cache_provider import NoOpCacheProvider
from core.lib.dependencies.cache import install_no_op_cache, warn_cache_unavailable
from core.lib.register.plugin import Plugin


def _load_plugins(app: FastAPI) -> List[Plugin]:
    """
    Dynamically loads all plugins from the `plugins/` directory.
    To be considered a plugin, the folder must contain a python file
    with the exact same name as the folder (e.g. plugins/my-plugin/my-plugin.py).
    Inside that module, it searches for subclasses of `Plugin`.
    """
    instances: List[Plugin] = []
    base_dir = Path("plugins")

    if not base_dir.exists() or not base_dir.is_dir():
        return instances

    # Iterate over all folders in `plugins/`
    for folder in base_dir.iterdir():
        if folder.is_dir():
            target_file = folder / f"{folder.name}.py"
            if target_file.exists() and target_file.is_file():
                # We create a pseudo-module name that includes the folder name, 
                # supporting folders with hyphens (which aren't valid python identifiers directly).
                # To support relative imports within the plugin, we structure the name gracefully.
                package_name = f"plugins.{folder.name}"
                module_name = f"{package_name}.{folder.name}"
                
                # Mock a package module in sys.modules so relative imports work smoothly
                if package_name not in sys.modules:
                    pkg_spec = importlib.machinery.ModuleSpec(package_name, None, is_package=True)
                    pkg_module = importlib.util.module_from_spec(pkg_spec)
                    pkg_module.__path__ = [str(folder.resolve())]
                    sys.modules[package_name] = pkg_module

                spec = importlib.util.spec_from_file_location(module_name, target_file)
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    # Register module before executing to support recursive/relative imports if any
                    sys.modules[module_name] = module
                    spec.loader.exec_module(module)

                    # Inspect the loaded module to find subclasses of Plugin
                    for name, obj in inspect.getmembers(module, inspect.isclass):
                        # Ensure obj is a class, a subclass of Plugin, and not Plugin itself
                        if issubclass(obj, Plugin) and obj is not Plugin:
                            # Avoid loading base classes that might be defined in the plugin itself
                            # We only want classes defined in the plugin's module, or we can just load all Plugin subclasses
                            if obj.__module__ == module_name:
                                # Instantiate the plugin and store it
                                plugin_instance = obj(app=app)
                                instances.append(plugin_instance)

    return instances


def load_lifespan_modules(base_dir: Path | None = None) -> List[str]:
    """
    Import every python file under `src/lifespan/` (recursively) so its
    @on_app_ready / @on_app_shutdown decorators self-register with ChannelEvent.

    Supported layouts (folders may omit __init__.py — namespace packages):
      src/lifespan/some.py
      src/lifespan/some/{any name}.py   (any depth)
    """
    base = base_dir or Path("src") / "lifespan"
    loaded: List[str] = []

    if not base.is_dir():
        return loaded

    for file in sorted(base.rglob("*.py")):
        if file.name.startswith("_"):
            continue
        module_name = ".".join(file.with_suffix("").parts)
        try:
            importlib.import_module(module_name)
            loaded.append(module_name)
            logger.info(f"[lifespan] registered: {module_name}")
        except Exception as e:
            # Non-fatal: one broken lifespan module must not prevent boot.
            logger.critical(f"[lifespan] failed to load {module_name}: {e}")

    return loaded


@asynccontextmanager
async def plugin_lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Manages the lifecycle of plugins for FastAPI application.
    - Loads plugins
    - Dispatches `.init()` on startup
    - Dispatches `.terminate()` on shutdown
    """
    install_no_op_cache(app)
    plugins = _load_plugins(app)

    # Execute startup logic
    ChannelEvent().emit_to("app.init").run(app=app)

    # Optimistic DB connectivity check — app starts regardless of DB state
    from core.database import ping_database
    try:
        await ping_database()
        app.state.database_available = True
        logger.info("[DB] Database connection established successfully.")
    except Exception as e:
        # Non-fatal: warn loudly but let the app boot (optimistic backend)
        app.state.database_available = False
        logger.critical(f"[DB] Database unavailable at startup: {e}")

    for plugin in plugins:
        plugin_name = type(plugin).__name__
        try:
            if inspect.iscoroutinefunction(plugin.init):
                await plugin.init()
            else:
                plugin.init()
        except Exception as e:
            # Non-fatal: a single plugin failing (e.g. DB unavailable) must not
            # prevent the rest of the app from booting.
            logger.critical(f"[Plugin:{plugin_name}] init() failed — skipping: {e}")

    if isinstance(getattr(app.state, "CACHE", None), NoOpCacheProvider):
        warn_cache_unavailable()

    # Register injectable dependencies
    from fastapi_injectable import register_app
    await register_app(app)
    
    # Pass control to FastAPI 
    ChannelEvent().emit_to("app.ready").run(app=app)
    
    yield

    # Execute shutdown logic
    ChannelEvent().emit_to("app.shutdown").run(app=app)
    for plugin in plugins:
        if inspect.iscoroutinefunction(plugin.terminate):
            await plugin.terminate()
        else:
            plugin.terminate()
