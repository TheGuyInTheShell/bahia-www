import functools
from typing import Any, Callable, Type, TypeVar

from core.lib.register.container import resolve
from core.lib.register.repository import Repository

T = TypeVar("T", bound=type)


def Repositories(*repository_classes: Type[Repository]) -> Callable[[T], T]:
    """
    Class decorator to inject repository instances directly into a service.

    It modifies the class's __init__ method to resolve each provided repository
    from the shared dependency_injector container (one singleton per class)
    and attach it directly to `self` using the repository's class name.

    ONLY subclasses of `core.lib.register.repository.Repository` are accepted —
    passing any other class raises a TypeError at decoration time.

    Usage:
        @Repositories(ProductsRepository)
        class ProductsService(Service):
            # Optional type hints for IDE autocompletion
            ProductsRepository: "ProductsRepository"

            async def list_active(self):
                # Access injected repository directly on self
                products = await self.ProductsRepository.list_active()
    """

    for repo_cls in repository_classes:
        if not (isinstance(repo_cls, type) and issubclass(repo_cls, Repository)):
            raise TypeError(
                f"@{Repositories.__name__} only accepts subclasses of Repository, "
                f"got {repo_cls!r}"
            )

    def decorator(cls: T) -> T:
        original_init = getattr(cls, "__init__", object.__init__)

        @functools.wraps(original_init)
        def new_init(self: Any, *args: Any, **kwargs: Any) -> None:
            # Call the original __init__ if it exists and is not object.__init__
            if original_init is not object.__init__:
                original_init(self, *args, **kwargs)

            # Resolve each singleton repository and attach it to the instance `self`
            for repo_cls in repository_classes:
                # Bind the singleton by its class name (e.g. self.ProductsRepository)
                setattr(self, repo_cls.__name__, resolve(repo_cls))

        setattr(cls, "__init__", new_init)
        return cls

    return decorator
