"""Contenedor IoC compartido (dependency_injector).

`@Services` / `@Repositories` registran aquí un `providers.Singleton` por clase:
el contenedor es la ÚNICA fábrica de servicios y repositorios del proceso, de
modo que cada clase tiene una sola instancia compartida — sobreescribible en
tests con `container.<Cls>.override(...)`, descartable con `reset()`.

Sin inyección por argumentos a propósito: cada clase ya resuelve sus propias
dependencias en su `__init__` decorado, así que los `__init__` propios
(`BinanceService._cache`, `BinancePipeline._consumers`) y los ciclos entre
servicios siguen funcionando tal cual.
"""

from typing import Type, TypeVar

from dependency_injector import containers, providers

T = TypeVar("T")

container = containers.DynamicContainer()

_providers: dict[type, providers.Singleton] = {}


def register(cls: Type[T]) -> providers.Singleton:
    """Registra (idempotente) el Singleton provider de `cls` en el contenedor."""
    provider = _providers.get(cls)
    if provider is not None:
        return provider

    existing = container.providers.get(cls.__name__)
    if existing is not None:
        raise TypeError(
            f"Container provider name collision: {cls.__name__!r} is already "
            f"registered for {getattr(existing, 'cls', existing)!r} (got {cls!r})"
        )

    provider = providers.Singleton(cls)
    _providers[cls] = provider
    container.set_provider(cls.__name__, provider)
    return provider


def resolve(cls: Type[T]) -> T:
    """Instancia única (singleton) de `cls`."""
    return register(cls)()


def reset() -> None:
    """Descarta las instancias retenidas; los providers siguen registrados."""
    container.reset_singletons()