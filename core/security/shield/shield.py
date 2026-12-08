from typing import (
    Callable,
    Any,
    TypeVar,
    Optional,
    Tuple,
    Type,
    List,
    Dict,
    ParamSpec,
)
from functools import wraps
import inspect

from fastapi import Request, Depends, HTTPException
from fastapi.params import Depends as DependsParam

from .types import PermissionDefinition, PermissionMeta, CanNode
from .registry import permission_registry
from .provider import ResolverProvider, BasicResolverProvider, Default401Resolver
from .errors import ShieldPermissionError
from .scanner import scan_permissions
from .socket import SocketSpec, register_spec_context

P = ParamSpec("P")
R = TypeVar("R")
T = TypeVar("T")


class Shield:
    """Fachada estatica para el framework Shield."""

    _resolvers: Dict[str, ResolverProvider] = {}
    _path_resolvers: Dict[str, ResolverProvider] = {}
    _global_resolver: ResolverProvider = Default401Resolver()
    _socket_resolver: Optional[ResolverProvider] = None

    @classmethod
    def _context_from_callable(cls, func: Any) -> Optional[str]:
        if func is None:
            return None

        target = inspect.unwrap(getattr(func, "__func__", func))
        direct_context = getattr(target, "__shield_context__", None)
        if direct_context:
            return direct_context

        try:
            cls_name = getattr(target, "__qualname__", "").split(".")[0]
            cls_obj = getattr(target, "__globals__", {}).get(cls_name)
            return getattr(cls_obj, "__shield_context__", None)
        except Exception:
            return None

    @classmethod
    def _resolver_for(
        cls,
        context: str,
        func: Any = None,
        resolver: Optional[ResolverProvider] = None,
    ) -> ResolverProvider:
        active_resolver = resolver
        if active_resolver is None:
            active_resolver = cls._resolvers.get(context)

        if active_resolver is None and func is not None:
            module_name = getattr(func, "__module__", "")
            for scan_path, scan_resolver in cls._path_resolvers.items():
                prefix = scan_path.replace("\\", ".").replace("/", ".").rstrip(".")
                if module_name == prefix or module_name.startswith(f"{prefix}."):
                    active_resolver = scan_resolver
                    break

        return active_resolver if active_resolver is not None else cls._global_resolver

    @staticmethod
    async def _resolve_permission(
        resolver: ResolverProvider,
        name: str,
        type_str: str,
        action: str,
        context: str,
        scopes: Optional[Tuple[str]],
        **kwargs: Any,
    ) -> bool:
        result = resolver.resolve(
            name=name,
            type_str=type_str,
            action=action,
            context=context,
            scopes=scopes,
            **kwargs,
        )
        if inspect.isawaitable(result):
            result = await result
        return bool(result)

    @classmethod
    async def authorize(cls, func: Any, request: Request) -> None:
        """Enforce every ``@Shield.need`` declaration outside FastAPI routing.

        Transports such as MCP do not execute FastAPI ``Depends`` attached by
        ``@need``; this method applies the same resolver checks at invocation.
        """
        permissions = getattr(func, "__shield_permissions__", ())
        if not permissions:
            raise HTTPException(status_code=403, detail="No permission declared.")

        for permission in permissions:
            context = (
                permission.get("context")
                or cls._context_from_callable(func)
                or "Global"
            )
            resolver = cls._resolver_for(context, func)
            allowed = await cls._resolve_permission(
                resolver,
                name=permission["name"],
                type_str=permission["type"],
                action=permission["action"],
                context=context,
                scopes=permission.get("scopes"),
                request=request,
            )
            if not allowed:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"No tienes el permiso requerido: {permission['name']} "
                        f"(acción: {permission['action']})"
                    ),
                )

    @staticmethod
    def _argument_specs(method_obj: Any) -> list[dict[str, Any]]:
        try:
            parameters = inspect.signature(method_obj).parameters.values()
        except (TypeError, ValueError):
            return []

        specs = []
        for parameter in parameters:
            default = parameter.default
            if isinstance(default, DependsParam):
                spec = getattr(default.dependency, "__shield_arg_spec__", None)
                if spec is not None:
                    specs.append(spec)
        return specs

    @classmethod
    def scan(
        cls,
        path: str,
        callback: Callable[[Dict[str, Any]], Any],
        context: Optional[str] = None,
        resolver: Optional[ResolverProvider] = None,
    ) -> None:
        """Escanea una carpeta recursivamente y expone el arbol de permisos al callback."""
        if resolver is not None:
            # Map by path for runtime module-based resolution
            cls._path_resolvers[path] = resolver
            if context:
                cls._resolvers[context] = resolver
            else:
                cls._global_resolver = resolver
        scan_permissions(path, callback, default_context=context)

    @staticmethod
    def register(
        cls_or_context: Optional[Any] = None, *, context: Optional[str] = None
    ) -> Any:
        """
        Decorador de clase.
        Puede usarse como @Shield.register o @Shield.register(context="MyModule")
        """

        def decorator(cls: Type[Any]) -> Type[Any]:
            setattr(cls, "__shield_context_marker__", True)
            ctx = context if context is not None else (cls.__name__)
            setattr(cls, "__shield_context__", ctx)

            # Inject class context into all @Shield.need guards that were
            # registered without an explicit context (holder[0] is None).
            # This avoids the fragile runtime globals lookup in shield_guard.
            for _, method_obj in inspect.getmembers(cls, predicate=callable):
                holders = getattr(method_obj, "__shield_context_holders__", [])
                if isinstance(holders, list):
                    for holder in holders:
                        if isinstance(holder, list) and holder and holder[0] is None:
                            holder[0] = ctx

                for arg_spec in Shield._argument_specs(method_obj):
                    holder = arg_spec["context_holder"]
                    if holder[0] is None:
                        holder[0] = ctx
                    permissions = getattr(method_obj, "__shield_permissions__", None)
                    if permissions is None:
                        permissions = []
                        setattr(method_obj, "__shield_permissions__", permissions)
                    permission = arg_spec["permission"]
                    permission["context"] = holder[0]
                    if permission not in permissions:
                        permissions.append(permission)

                # @Shield.socket: inyectar contexto + registrar en el registry
                specs = getattr(method_obj, "__shield_socket_specs__", [])
                for spec in specs:
                    socket_context = spec.context_holder[0] or ctx
                    register_spec_context(spec, socket_context)
                    permission_registry.add(
                        PermissionDefinition(
                            name=spec.name,
                            action=spec.action,
                            type=spec.type,
                            description=spec.description,
                            context=socket_context,
                            meta=PermissionMeta(),
                        )
                    )

            return cls

        if inspect.isclass(cls_or_context) or isinstance(cls_or_context, type):
            # Used as @Shield.register sin parenthesis
            return decorator(cls_or_context)

        return decorator

    @staticmethod
    def need(
        name: str,
        action: str,
        type: str,
        context: Optional[str] = None,
        description: str = "",
        scopes: Optional[Tuple[str]] = None,
        resolver: Optional[ResolverProvider] = None,
        meta: List[Tuple[Optional[str], Optional[str]]] = [(None, None)],
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """
        Decorador para un endpoint/metodo. Asigna la necesidad de un permiso.
        """

        def decorator(func: Callable[P, R]) -> Callable[P, R]:
            if not hasattr(func, "__shield_permissions__"):
                setattr(func, "__shield_permissions__", [])

            p_data = {
                "name": name,
                "action": action,
                "description": description,
                "type": type,
                "context": context,
                "scopes": scopes,
                "meta": meta,
            }
            getattr(func, "__shield_permissions__").append(p_data)

            if not hasattr(func, "__dependencies__"):
                setattr(func, "__dependencies__", [])

            # Mutable holder so @Shield.register can inject the class context
            # without relying on a fragile runtime globals lookup.
            context_holder: List[Optional[str]] = [context]
            if not hasattr(func, "__shield_context_holders__"):
                setattr(func, "__shield_context_holders__", [])
            getattr(func, "__shield_context_holders__").append(context_holder)

            async def shield_guard(request: Request) -> None:
                # 1. Primary: context injected by @Shield.register at decoration time
                actual_context = (
                    context_holder[0]
                    or Shield._context_from_callable(func)
                    or "Global"
                )
                active_resolver = Shield._resolver_for(actual_context, func, resolver)

                if not await Shield._resolve_permission(
                    active_resolver,
                    name=name,
                    type_str=type,
                    action=action,
                    context=actual_context,
                    scopes=scopes,
                    request=request,
                ):
                    raise HTTPException(
                        status_code=403,
                        detail=f"No tienes el permiso requerido: {name} (acción: {action})",
                    )

            getattr(func, "__dependencies__").append(Depends(shield_guard))

            @wraps(func)
            def wrapper(*args: Any, **kwargs: Any) -> R:
                return func(*args, **kwargs) 

            return wrapper 

        return decorator

    @staticmethod
    def socket(
        name: str,
        action: str = "connection",
        type: str = "socket",
        description: str = "",
        context: Optional[str] = None,
        scopes: Optional[Tuple[str]] = None,
        resolver: Optional[ResolverProvider] = None,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """
        Decorador para handlers de Socket.IO. Marca el permiso requerido
        (registry + guard instalado por auto_router_sockets).

        Deny-by-default en clases con @Shield.register(context=...):
        eventos sin este decorador son denegados (undocumented_event).
        """

        def decorator(func: Callable[P, R]) -> Callable[P, R]:
            holder: List[Optional[str]] = [context]
            if not hasattr(func, "__shield_context_holders__"):
                setattr(func, "__shield_context_holders__", [])
            getattr(func, "__shield_context_holders__").append(holder)

            spec = SocketSpec(
                name=name,
                action=action,
                type=type,
                description=description,
                scopes=scopes,
                resolver=resolver,
                context_holder=holder,
            )
            if not hasattr(func, "__shield_socket_specs__"):
                setattr(func, "__shield_socket_specs__", [])
            getattr(func, "__shield_socket_specs__").append(spec)
            return func

        return decorator

    @classmethod
    def set_socket_resolver(cls, resolver: ResolverProvider) -> None:
        """Registra el resolver por defecto para permisos type='socket'."""
        cls._socket_resolver = resolver

    @classmethod
    def get_socket_resolver(cls, context: Optional[str]) -> Optional[ResolverProvider]:
        """Resuelve: explícito por contexto → global socket resolver."""
        ctx_resolver = cls._resolvers.get(context) if context else None
        if ctx_resolver is not None and hasattr(ctx_resolver, "resolve_socket"):
            return ctx_resolver
        return cls._socket_resolver

    @staticmethod
    def basic(
        resolver: BasicResolverProvider,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """
        Decorador para endpoints que solo requieren validación a nivel petición (ej. API keys).
        """

        def decorator(func: Callable[P, R]) -> Callable[P, R]:
            if not hasattr(func, "__dependencies__"):
                setattr(func, "__dependencies__", [])

            async def basic_guard(request: Request) -> None:
                res = resolver.resolve(request)
                if inspect.isawaitable(res):
                    res = await res

                if not res:
                    raise HTTPException(
                        status_code=401,
                        detail="Acceso denegado (Invalid/Missing Credentials)",
                    )

            getattr(func, "__dependencies__").append(Depends(basic_guard))

            @wraps(func)
            def wrapper(*args: Any, **kwargs: Any) -> R:
                return func(*args, **kwargs) 

            return wrapper 

        return decorator

    @staticmethod
    def arg(
        name: str,
        action: str,
        type: str,
        description: str,
        default: T,
        context: Optional[str] = None,
        meta: Tuple[Optional[str], Optional[str]] = (None, None),
    ) -> Any:
        """
        Protege un argumento usando una dependencia real de FastAPI.
        """
        context_holder: List[Optional[str]] = [context]
        meta_pairs = [meta] if len(meta) == 2 and not isinstance(meta[0], tuple) else list(meta)

        async def arg_guard(request: Request) -> T:
            endpoint = request.scope.get("endpoint")
            actual_context = (
                context_holder[0]
                or Shield._context_from_callable(endpoint)
                or "Global"
            )
            resolver = Shield._resolver_for(actual_context, endpoint)
            if not await Shield._resolve_permission(
                resolver,
                name=name,
                type_str=type,
                action=action,
                context=actual_context,
                scopes=None,
                request=request,
            ):
                raise HTTPException(
                    status_code=403,
                    detail=f"No tienes el permiso requerido: {name} (acción: {action})",
                )
            return default

        arg_guard.__shield_arg_spec__ = {
            "context_holder": context_holder,
            "permission": {
                "name": name,
                "action": action,
                "description": description,
                "type": type,
                "context": context,
                "scopes": None,
                "meta": meta_pairs,
            },
        }
        return Depends(arg_guard)

    @staticmethod
    def create(
        name: str,
        action: str,
        type: str,
        description: str,
        context: str,
        meta: List[Tuple[Optional[str], Optional[str]]] = [(None, None)],
        CreationProvider: Optional[Callable[..., Any]] = None,
    ) -> None:
        """
        Registro manual imperativo de un permiso.
        """
        definition = PermissionDefinition(
            name=name,
            action=action,
            type=type,
            description=description,
            context=context,
            meta=PermissionMeta.from_list(meta),
        )
        permission_registry.add(definition)
        if CreationProvider:
            CreationProvider(definition)

    @staticmethod
    def use(
        name: str, action: str, type: str, context: str, scopes: Tuple[str] | None
    ) -> Callable[[ResolverProvider, Callable[..., Any]], Any]:
        """
        Uso de comprobacion imperativa en codigo.
        Retorna currying function esperando args (Provider, Callback).
        """

        def applier(provider: ResolverProvider, callback: Callable[..., Any]) -> Any:
            # Inject arguments to the provider as requested
            has_permission = provider.resolve(name, type, action, context, scopes)

            if inspect.isawaitable(has_permission):
                async def async_applier() -> Any:
                    if not await has_permission:
                        raise ShieldPermissionError(
                            name=name, type_str=type, context=context
                        )
                    return callback()

                return async_applier()

            if not has_permission:
                raise ShieldPermissionError(name=name, type_str=type, context=context)
            return callback()

        return applier

    @staticmethod
    def can(
        name: str,
        action: str,
        type_str: str,
        description: str,
        meta: Optional[List[Tuple[Optional[str], Optional[str]]]] = None,
    ) -> CanNode:
        """
        Crea un descriptor de permiso declarativo (``CanNode``) para usar
        dentro de una clase ``ShieldGroup`` o ``ChildrenClass``.

        El contexto **no** se pasa aquí; lo hereda del ``ShieldGroup`` padre
        en el momento del registro.

        Parámetros
        ----------
        name:
            Identificador único del permiso (ej. ``"chinese_restaurant.menu"``).
        action:
            Operación protegida (ej. ``"read"``, ``"write"``, ``"execute"``).
        type_str:
            Categoría funcional del permiso (ej. ``"ui"``, ``"api"``).
        description:
            Descripción legible del permiso (requerida).
        meta:
            Lista de pares ``[(key, value), ...]`` para metadata extendida.

        Ejemplo::

            Shield.can(
                "chinese_restaurant", "read", "ui",
                description="Acceso al módulo restaurante",
                meta=[("icon", "mdi-food-fork-drink")],
            ).children(ChineseRestaurantChildren)
        """
        return CanNode(
            name=name,
            action=action,
            type_str=type_str,
            description=description,
            meta=meta,
        )
