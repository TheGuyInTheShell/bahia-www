"""
Registros singleton de rutas para Apis, Pages y Partials.

Cada auto-router alimenta su registro durante el startup.
Los registros son append-only y thread-safe para lectura concurrente.
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Any, ClassVar, Optional


@dataclass(frozen=True)
class RouteInfo:
    """Metadatos de una ruta registrada por un auto-router.

    Attributes:
        prefix: Prefijo HTTP completo. Ej. ``"/partials/binance"``.
        path: Path relativo al prefix. Ej. ``"/order-book/{ad_id}"``.
        http_method: Método HTTP en mayúsculas. Ej. ``"GET"``.
        handler_name: Nombre del método handler. Ej. ``"order_book"``.
        class_name: Nombre de la clase controladora. Ej. ``"BinanceMonitorPartial"``.
    """

    prefix: str
    path: str
    http_method: str
    handler_name: str
    class_name: str

    @property
    def full_path(self) -> str:
        """Ruta HTTP completa: prefix + path."""
        prefix = self.prefix.rstrip("/")
        path = self.path if self.path.startswith("/") else f"/{self.path}"
        return f"{prefix}{path}"


class _RouteRegistry:
    """Registro singleton append-only de rutas.

    Patrón de uso:
        registry = Apis()   # siempre devuelve la misma instancia
        registry.register(RouteInfo(...))
        routes = registry.all()
    """

    _instance: ClassVar[Optional["_RouteRegistry"]] = None
    _lock: ClassVar[Lock] = Lock()

    def __new__(cls) -> "_RouteRegistry":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    instance._routes: list[RouteInfo] = []
                    instance._routes_lock: Lock = Lock()
                    cls._instance = instance
        return cls._instance  # type: ignore[return-value]

    def register(self, info: RouteInfo) -> None:
        """Añade una ruta al registro. Idempotente si ya existe."""
        with self._routes_lock:
            if info not in self._routes:
                self._routes.append(info)

    def all(self) -> list[RouteInfo]:
        """Devuelve una copia de todas las rutas registradas."""
        with self._routes_lock:
            return list(self._routes)

    def by_prefix(self, prefix: str) -> list[RouteInfo]:
        """Filtra rutas cuyo prefix empiece con el valor dado."""
        with self._routes_lock:
            return [r for r in self._routes if r.prefix.startswith(prefix)]

    def by_class(self, class_name: str) -> list[RouteInfo]:
        """Filtra rutas pertenecientes a una clase controladora."""
        with self._routes_lock:
            return [r for r in self._routes if r.class_name == class_name]

    def _reset(self) -> None:
        """Limpia el registro. SOLO para usar en fixtures de tests."""
        with self._routes_lock:
            self._routes.clear()


class Apis(_RouteRegistry):
    """Registro singleton de rutas de API (auto_router_api).

    Attributes:
        prefix: Prefijo HTTP de la API. Ej. ``"/api/v1"``.
        controllers_path: Ruta del directorio raíz de controllers. Ej. ``"src/api"``.
    """

    _instance: ClassVar[Optional["Apis"]] = None
    _lock: ClassVar[Lock] = Lock()

    def __new__(cls) -> "Apis":
        instance = super().__new__(cls)
        # Inicializar atributos de configuración solo en la primera creación
        if not hasattr(instance, "prefix"):
            instance.prefix: str = ""
            instance.controllers_path: str = ""
        return instance  # type: ignore[return-value]

    def configure(self, *, prefix: str, controllers_path: str) -> None:
        """Captura los parámetros del auto_router_api (excluye app).

        Args:
            prefix: Prefijo HTTP de la API. Ej. ``"/api/v1"``.
            controllers_path: Ruta del directorio raíz de controllers.
        """
        self.prefix = prefix
        self.controllers_path = controllers_path


class Pages(_RouteRegistry):
    """Registro singleton de rutas de páginas (auto_router_templates).

    Attributes:
        template_provider: Instancia del motor de renderizado (Jinja2Templates, etc.).
        prefix: Prefijo HTTP de las páginas. Ej. ``""``.
        controllers_path: Ruta del directorio raíz de templates. Ej. ``"src/app/templates"``.
        statics_prefix: Prefijo HTTP para archivos estáticos. Ej. ``"/app-static"``.
        statics_path: Ruta del directorio de archivos estáticos. Ej. ``"src/app/web/out"``.
    """

    _instance: ClassVar[Optional["Pages"]] = None
    _lock: ClassVar[Lock] = Lock()

    def __new__(cls) -> "Pages":
        instance = super().__new__(cls)
        if not hasattr(instance, "prefix"):
            instance.template_provider: Any = None
            instance.prefix: str = ""
            instance.controllers_path: str = ""
            instance.statics_prefix: str = ""
            instance.statics_path: str = ""
        return instance  # type: ignore[return-value]

    def configure(
        self,
        *,
        template_provider: Any,
        prefix: str,
        controllers_path: str,
        statics_prefix: str = "",
        statics_path: str = "",
    ) -> None:
        """Captura los parámetros del auto_router_templates (excluye app).

        Args:
            template_provider: Instancia del motor de renderizado de templates.
            prefix: Prefijo HTTP de las páginas.
            controllers_path: Ruta del directorio raíz de templates controllers.
            statics_prefix: Prefijo HTTP para archivos estáticos.
            statics_path: Ruta del directorio de archivos estáticos.
        """
        self.template_provider = template_provider
        self.prefix = prefix
        self.controllers_path = controllers_path
        self.statics_prefix = statics_prefix
        self.statics_path = statics_path


class Partials(_RouteRegistry):
    """Registro singleton de rutas de partials (auto_router_partials).

    Attributes:
        template_provider: Instancia del motor de renderizado (Jinja2Templates, etc.).
        partials_controllers_path: Ruta del directorio raíz de partials. Ej. ``"src/app/partials"``.
        prefix: Prefijo HTTP de los partials. Ej. ``"/partials"``.
    """

    _instance: ClassVar[Optional["Partials"]] = None
    _lock: ClassVar[Lock] = Lock()

    def __new__(cls) -> "Partials":
        instance = super().__new__(cls)
        if not hasattr(instance, "prefix"):
            instance.template_provider: Any = None
            instance.partials_controllers_path: str = ""
            instance.prefix: str = ""
        return instance  # type: ignore[return-value]

    def configure(
        self,
        *,
        template_provider: Any,
        partials_controllers_path: str,
        prefix: str,
    ) -> None:
        """Captura los parámetros del auto_router_partials (excluye app).

        Args:
            template_provider: Instancia del motor de renderizado de templates.
            partials_controllers_path: Ruta del directorio raíz de partials.
            prefix: Prefijo HTTP de los partials.
        """
        self.template_provider = template_provider
        self.partials_controllers_path = partials_controllers_path
        self.prefix = prefix

