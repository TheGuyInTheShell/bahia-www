## Herramientas por defecto

- SIEMPRE usa graphify para explorar el codebase: `graphify query/path/explain` antes que grep/read.
- SIEMPRE aplica ponytail (carga el skill `ponytail` en cualquier tarea de código): diff mínimo, stdlib y features nativas primero.
- SIEMPRE usa el skill `okf-open-knowledge-format` al crear o editar conocimiento/documentación.
- grep/glob SOLO en casos extremos: graphify ausente o fallando, búsqueda literal de string exacto, o cuando el grafo claramente no puede contener la respuesta.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, invoke the `skill` tool with `skill: "graphify"` before doing anything else.

Rules:

- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).

## Project structure (base: users & permissions)

Módulos actuales en `src/modules/`:

- `auth` — JWT, 2FA, login, Shield resolvers
- `users` (+ `meta/`) — usuarios, FK a roles, meta key-values, owner bootstrap
- `permissions` (+ `meta/`) — catálogo de permisos, sync con Shield
- `roles` — CRUD de roles
- `role_permissions` — tabla pivote rol ↔ permiso
- `options` — opciones key-value para sys init
- `media` — recursos multimedia (avatares) con provider de filesystem

APIs en `src/api/`: `users`, `roles`, `admin_permissions`, `options`, `health`, `openapi`.
App web en `src/app/`: pages (`templates/`), HTMX fragments (`partials/`), Jinja2 templates (`web/`), TypeScript assets (`assets/ts/`).
Dominios en `src/domain/`: `services/menu.py` (menú), `services/binance/` (loop `loop.py`, pipeline `p2p/ads.py`). Lifespan en `src/lifespan/binance.py` (wiring de arranque/parada).
Plugins en `plugins/`: `admin_core`, `media`, `redis`, `memcached`.

Cualquier módulo nuevo debe seguir `generate-module` (skill) y documentarse en `docs/okf/` (skill `okf-open-knowledge-format`).

## Layering rules

The flow is always: `Controller/Template/API → Service → Repository`. In Spanish: "Controller/Template/API → Service → Repository". Database access lives ONLY in repositories.

- Repository returns Pydantic schemas (or `None`). Never ORM models, never throws business exceptions (service decides via `ServiceResult`).
- Repository injects the session: `db: AsyncSession = Depends(get_async_db)` on `@injectable` methods.
- Repositories are injected into services with `@Repositories(XRepository)` (only accepts `Repository` subclasses). Services with `@Services(XService)`. Both resolve singletons from the shared IoC container (`core/lib/register/container.py`, `resolve()`/`reset()`). Never instantiate either manually.
- Naming: `get_by_id`, `get_by_<col>`, `list_*`, `create`, `update`, `delete`.
- Module repositories: `src/modules/<module>/repository.py`. Domain repositories (cross-module/complex queries): `src/domain/repository/<domain>.py`. Raw SQL (`text()`) allowed in both.
- Module services may call other modules' services. Complex business logic lives in `domain/services/`.
- Controllers/templates never touch repositories or db directly — always via a service.
- Modules NEVER import from `src/domain/` (one-way: domain → modules). Each module owns its own `exceptions.py`.
- API folders own their `helpers.py` (functions of that endpoint surface) and `types.py` (pydantic request/response models + `TypedDict` payloads) — never inline them in controllers. Controllers return TypedDicts/pydantic models, not raw `dict[str, Any]`.
- `src/api/` holds endpoints only: one folder per surface, with its `controller.py`, `helpers.py` and `types.py`. There is no shared `api/utils` bucket. Cross-cutting HTTP pieces live in `core/lib/http/` (`api_error`, `correlation_id`), locale resolution in `core/lib/i18n/dependencies.py`, and identity resolution in the module service (`UsersService.get_current_user_id`). An endpoint calls that service and renders its error with the same envelope as any other failure.
- Every `BaseError` subclass declares its own `status_code` next to its `message` and `code`; the HTTP layer only forwards it. There is no code-to-status table in the API layer.
- Sockets: `@Shield.socket(name=..., action=..., type="socket", description=...)` sobre cada handler WebSocket + clase con `@Shield.register(context=...)`. Deny-by-default: evento sin spec en clase protegida → `socket_error{undocumented_event}`. Handshake exige JWT (resolver global `AuthSocketShield`). Escape hatch legacy: `__shield_open__ = True`.
- Lifespan wiring lives in `src/lifespan/<domain>.py` (`@on_app_ready` / `@on_app_shutdown`). `main.py` calls `load_lifespan_modules()` (public, in `plugin_loader.py`), which imports every file under `src/lifespan/` recursively — file (`binance.py`) or folder (`binance/hooks.py`) layouts, `_`-prefixed files skipped. Never wire lifespan from a module `__init__`.
- Hooks/ChannelEvent are lifecycle-agnostic (stock updates, logging, reactive services, sockets).

## ServiceResult pattern

TODOS los métodos de service retornan `ServiceResult[T] = tuple[Optional[T], Optional[BaseError]]`:

```python
result, error = await self.XService.some_method(...)
if error:
    return api_error(error, correlation_id(request))
return result
```

- Éxito: `(value, None)`. Fallo: `(None, error_instance)`.
- Los errores se definen en `exceptions.py` del módulo/domain (subclases de `BaseError`).
- Cada clase de error declara `message`, `code` y `status_code`; `api_error` (en `core/lib/http/errors.py`) solo compone el sobre con el estado que la clase declara.
- Los controllers/templates traducen `ServiceResult` a HTTP: `api_error(error, correlation_id(request))` → 4xx/5xx.
- Services NUNCA lanzan `HTTPException` de FastAPI.

## Module structure convention

Cada módulo en `src/modules/<name>/`:

```
src/modules/<name>/
├── __init__.py
├── models.py          # SQLAlchemy 2.0, hereda BasicBaseAsync
├── schemas.py         # Pydantic v2: CreateX, UpdateX, X (read)
├── repository.py      # única capa de datos (select, text, execute)
├── services.py        # lógica de negocio, @handle_service_errors, ServiceResult
├── exceptions.py      # XError(BaseError), XNotFoundError, re-exporta ServiceResult
├── hooks.py           # opcional: on_<event> / trigger_<event>
└── meta/              # opcional: submódulo con models/schemas/repository/services propios
```

## Submódulos por concepto

Cuando un módulo representa un modelo de datos con **varios conceptos anidables** —cada uno con su propio ciclo de vida, sus propias reglas y sus propias columnas— **no amontones los modelos ni los services en un único `models.py` / `services.py`**. Divide el módulo en submódulos, uno por concepto, y anídalos:

```
src/modules/<name>/
├── __init__.py
├── capabilities.py     # opcional: capacidades y reglas compartidas del dominio
├── constants.py       # opcional: constantes compartidas del dominio
├── exceptions.py      # errores base compartidos por los submódulos
├── <concepto_a>/
│   ├── __init__.py
│   ├── models.py
│   ├── schemas.py
│   ├── repository.py
│   ├── services.py
│   ├── exceptions.py
│   └── constants.py   # opcional: estados propios del concepto
├── <concepto_b>/
│   └── ...
└── <cross_cutting>/   # opcional: servicio transversal (p. ej. authorization)
    ├── __init__.py
    ├── schemas.py
    └── services.py
```

Reglas:

- **Un concepto por submódulo.** Cada submódulo tiene sus `models.py`, `schemas.py`, `repository.py` y `services.py` con el mismo nombre de concepto. Un `models.py` con diez modelos o un `services.py` con seis servicios es el smell que dispara la división.
- **Cada submódulo se registra solo.** `core/database/models_registry.py` descubre `models.py` de forma recursiva bajo `src/modules/`, así que un modelo anidado se registra en su metadata sin tocar el registro. El submódulo importa sus modelos y constantes directamente; no hay `models.py` agregador en el padre.
- **El padre guarda lo transversal, no lo conceptual.** Capacidades, cursor codec, errores base y el servicio de autorización viven en el módulo padre o en un submódulo `cross_cutting`; los modelos y services de un concepto no.
- **Las reglas de capas no cambian dentro del submódulo.** `Controller → Service → Repository` sigue valiendo: el submódulo no accede a la base de datos fuera de su `repository.py` y devuelve schemas Pydantic, nunca modelos ORM.
- **Los imports usan rutas relativas al paquete.** `from ..exceptions import ...` para lo que vive en el padre; `from .models import ...` para lo propio.
- **Nombra las clases por concepto, no por archivo.** `Workspace`, `WorkspaceMembership`, `ActorProfile`… El nombre de la tabla es plural o snake_case del concepto; el de la clase, en singular y en CamelCase.
- **Documenta el submódulo en `docs/okf/`** con su propia ficha si tiene superficie propia (API, reglas o estados).

## Shield conventions

- `@Shield.register(context="...")` en la clase controller (API, Template, Partial).
- `@Shield.need(name=..., action=..., type=..., description=...)` en cada endpoint/ruta que requiera permiso.
- `Shield.scan()` en `main.py` sincroniza los permisos declarados con la BD al iniciar.
- Permisos de UI (menú) se declaran en `src/app/context/menu.py` con `ShieldGroup` + `Shield.can()`.
- Resolvers: `AuthShieldApi` (API), `AuthShieldApp` (web/app) — ambos en `src/modules/auth/shields.py`.

## Testing conventions

- pytest con `asyncio_mode = "auto"` (pyproject.toml).
- Testpaths: `src/tests`, `core/tests`.
- `src/tests/unitaries/conftest.py`: fixtures `mock_db` (AsyncMock), `seed_data` (role + user mocks), `clean_registry` (autouse — limpia Shield registry).
- `src/tests/integration/conftest.py`: `TestClient` desde `main.py`.
- `src/tests/unitaries/test_architecture_guard.py`: verifica que services nunca toquen la DB directamente. La `ALLOWLIST` solo se reduce, jamás crece.
- Tests de API usan `TestClient` + fixtures de BD en memoria.

## Migrations

- Alembic en `core/migrations/` con async env.
- `alembic upgrade head` antes de arrancar (ver `start.sh`).
- `cli.py` genera stubs; scaffolding real en `.specify/scripts/python/`.
- Esquema único: `1ed9077763bc_initial_schema` (regenerado desde cero desde los modelos actuales). No añadir migraciones de legado.

## Frontend conventions

- Server-rendered: Jinja2 templates en `src/app/web/pages/` + `components/`.
- HTMX fragments via `src/app/partials/<area>/partial.py`; componen HTML con `fastcore.xml`.
- CSS: Tailwind v4 + DaisyUI 5. Build: rolldown → `src/app/web/out/`.
- TypeScript assets en `src/app/assets/ts/`, bundeados por página (sign/in, settings/{profile,roles,users}, sys/init, icons, toast, socket).
- `@enqueue_js` / `@enqueue_css` en controllers inyectan scripts/styles por ruta.
- Layouts: `base.html` (shell), `panel.html` (dashboard con sidebar drawer).
- Copy de interfaz: no uses textos visuales genéricos, ornamentales o innecesarios para rellenar estados; prioriza la señal visual, la jerarquía y la accesibilidad. Los estados de carga deben usar un indicador visual con `aria-label` o texto accesible no visible cuando no aporte información al usuario.

### Template architecture (non-negotiable)

- **Toda página hereda de `base.html` a través de un layout compartido** (`layouts/panel.html`, `layouts/home.html`, `layouts/settings.html`, `layouts/bahia.html`). Un template de página o de layout **NUNCA** redeclara `<html>`, `<head>` ni `<body>`; solo sobrescribe bloques (`content`, `toolbar`, `scripts`).
- `layouts/bahia.html` **compone** `layouts/panel.html`; no es un documento HTML autónomo. No reintroduzcas un shell HTML propio en ningún layout.
- Los cambios de `<head>` (CSS, JS, meta, CSRF) se hacen **desde Python**: `@enqueue_css`, `@enqueue_js`, `@CSRF`, `_injectable.head.metas` o un servicio equivalente. Nunca escribas etiquetas de `<head>` a mano en el contenido de una página ni dupliques el shell para “añadir algo al head”.
- Los assets compartidos del panel viven en `src/app/context/page_assets.py` (`page_assets`). Bahía y sus subtemplates lo importan; cada página añade solo sus assets específicos con `@enqueue_js`.
- **El menú no se hardcodea** en layouts ni páginas. Se renderiza desde `MenuService.get_menu_component(request, app=...)`; las etiquetas salen de `src/app/translates/<locale>/menu.json`. Los layouts compartidos solo insertan `{{ menu | safe }}`.
- Si una vista necesita un shell distinto, **extiende el layout más cercano y sobrescribe bloques**. No copies el documento HTML ni mezcles dos shells.
- Las pruebas de una vista deben verificar que hay un solo `<html>`, que se hereda el shell compartido, que el menú viene del servicio traducido y que los assets/meta se inyectan desde Python.

### NEVER

NUNCA, bajo ninguna circunstancia:

1. NUNCA escribas SQL, `select()`, `db.execute`, `text()`, ni uses model helpers (`find_one`, `find_by_colunm`, `.save(db)`, `.update()`, `.delete()`) fuera de un repository. Ni en services, controllers, templates, partials, APIs ni hooks. No existe la excepción "es una query simple" — toda consulta, por trivial que sea, vive en un repository.
2. NUNCA lances excepciones de negocio desde un repository. Devuelve `None` / colección vacía; el service decide el error vía `ServiceResult`.
3. NUNCA llames a un repository desde controller/template/API. Siempre vía service.
4. NUNCA dejes escapar un ORM model fuera del repository. Su API pública devuelve únicamente schemas Pydantic.
5. NUNCA pongas lógica de negocio compleja (cálculos de precio/stock, validaciones cruzadas entre módulos) en un service de módulo. Vive en `domain/services/`.
6. NUNCA instancies services o repositories manualmente si existe el mecanismo de inyección (`@Services` / `@Repositories`).
7. NUNCA agregues entradas nuevas a la allowlist del guard arquitectónico (tests) para hacer pasar código que viola las reglas. La allowlist solo se reduce durante la migración, jamás crece.
8. NUNCA modifiques el guard arquitectónico para hacerlo menos estricto.
9. NUNCA rompas el flujo `Controller → Service → Repository` añadiendo atajos "temporales".
10. NUNCA uses grep o busquedas mediante consola SIEMPRE usa graphify y okf para buscar dentro de archivos.
11. NUNCA agregues copy feo, genérico o innecesario en interfaces — especialmente mensajes de carga repetitivos, placeholders decorativos o explicaciones obvias. Si un spinner comunica el estado, no muestres también "Cargando...".
12. NUNCA crees una carpeta `src/api/utils` (ni ningún cajón compartido dentro de `src/api/`). `src/api/` es solo para endpoints: cada superficie tiene su `controller.py` y sus `helpers.py` / `types.py` propios. Lo transversal vive en `core/` (HTTP en `core/lib/http/`, idioma en `core/lib/i18n/`) o en el service del módulo que posee el concepto (por ejemplo la identidad en `UsersService.get_current_user_id`).
13. NUNCA resuelvas el estado HTTP de un error con un diccionario código→estado. Cada clase que hereda de `BaseError` declara su propio `status_code`.
