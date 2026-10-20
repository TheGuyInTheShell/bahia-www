# Service Layer and Dependency Injection

The application implements a decoupled architecture using a custom service layer. Services are responsible for business logic and data access, and they can be injected into any class using a custom decorator.

## Service Base Class

All services should inherit from the `Service` base class (`core/lib/register/service.py`).

```python
from core.lib.register import Service

class AuthService(Service):
    async def authenticate(self, credentials):
        ...
```

---

## Service Injection (@Services)

The `@Services` class decorator (`core/lib/decorators/services.py`) is the primary way to inject service instances. It resolves each requested service class from the shared IoC container and attaches the resulting instance to the decorated object.

### Usage

```python
from core.lib.decorators import Services
from src.modules.auth.services import AuthService
from src.modules.users.services import UsersService

@Services(AuthService, UsersService)
class MyController(Controller):
    # Optional typing for IDE support
    AuthService: AuthService
    UsersService: UsersService

    async def my_handler(self, request: Request):
        # Access services directly
        user = await self.UsersService.get_user(...)
        token = await self.AuthService.generate_token(user)
        return {"token": token}
```

### Benefits
- **Minimal Coupling**: Classes don't need to know how to instantiate their dependencies.
- **Improved Readability**: Constructors remain clean and focused on initialization logic.
- **Easy Mocking**: Dependencies can be replaced through the container during testing.

### Container singletons

`@Services` and `@Repositories` share one IoC container — `core/lib/register/container.py`:

```python
container = containers.DynamicContainer()   # dependency_injector

def register(cls):  # idempotent: providers.Singleton(cls) published as container.<ClassName>
def resolve(cls):   # container-managed instance (one per process)
def reset():        # drop retained instances (container.reset_singletons())
```

Consequences worth knowing:

- Every decorated class has exactly **one** instance per process. Two controllers asking for `AuthService` get the same object (before, each consumer built its own copy), so process-level state such as `BinanceService._cache` is shared by design.
- No argument injection: each class resolves its own dependencies inside the rewritten `__init__`, so custom `__init__` bodies and service↔service cycles keep working unchanged.
- Two injected classes sharing a `__name__` raise `TypeError` at decoration time instead of silently overwriting each other's provider.

Overriding in tests:

```python
from dependency_injector import providers
from core.lib.register.container import container, reset

container.ProductsRepository.override(providers.Object(fake_repository))
try:
    ...  # get_product now uses fake_repository
finally:
    container.ProductsRepository.reset_override()

reset()  # optional: force fresh instances on next access
```

---

## Internal Dependency Resolution (fastapi_injectable)

To allow FastAPI-style dependency injection (`Depends()`) within the service layer (where there is no active request handler), the project integrates the `fastapi_injectable` library.

### @injectable Decorator
Use the `@injectable` decorator on service methods to resolve `Depends()` parameters internally.

```python
from fastapi_injectable import injectable
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_async_db

class UsersService(Service):
    @injectable
    async def get_current_user(self, db: AsyncSession = Depends(get_async_db)):
        # `db` is automatically resolved here using the provided dependency
        ...
```

### Application Registration
The dependency injection system is initialized during the application lifespan in `core/lib/register/plugin_loader.py`:

```python
from fastapi_injectable import register_app

async def plugin_lifespan(app: FastAPI):
    ...
    await register_app(app)
    ...
```

### Testing and Mocking
`fastapi_injectable` is particularly useful for testing because it allows you to **mock FastAPI requests** and override dependencies within the service layer, enabling you to run service logic that relies on `Depends()` in isolation or during the application's lifespan setup.
