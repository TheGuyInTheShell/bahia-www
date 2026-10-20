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
- API folders own their `helpers.py` (shared functions, e.g. `current_user_id` raising 401) and `types.py` (pydantic request/response models + `TypedDict` payloads) — never inline them in controllers. Controllers return TypedDicts/pydantic models, not raw `dict[str, Any]`.
- Sockets: `@Shield.socket(name=..., action=..., type="socket", description=...)` sobre cada handler WebSocket + clase con `@Shield.register(context=...)`. Deny-by-default: evento sin spec en clase protegida → `socket_error{undocumented_event}`. Handshake exige JWT (resolver global `AuthSocketShield`). Escape hatch legacy: `__shield_open__ = True`.
- Lifespan wiring lives in `src/lifespan/<domain>.py` (`@on_app_ready` / `@on_app_shutdown`). `main.py` calls `load_lifespan_modules()` (public, in `plugin_loader.py`), which imports every file under `src/lifespan/` recursively — file (`binance.py`) or folder (`binance/hooks.py`) layouts, `_`-prefixed files skipped. Never wire lifespan from a module `__init__`.
- Hooks/ChannelEvent are lifecycle-agnostic (stock updates, logging, reactive services, sockets).

## ServiceResult pattern

TODOS los métodos de service retornan `ServiceResult[T] = tuple[Optional[T], Optional[BaseError]]`:

```python
result, error = await self.XService.some_method(...)
if error:
    return error_response(error)
return result
```

- Éxito: `(value, None)`. Fallo: `(None, error_instance)`.
- Los errores se definen en `exceptions.py` del módulo/domain (subclases de `BaseError`).
- Los controllers/templates traducen `ServiceResult` a HTTP: `error_response(error)` → 4xx/5xx.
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

## Modelo funcional de intercambio y liquidación (51 reglas para agentes)

1. Trata este modelo como comportamiento acordado; verifica el código antes de asumir que una pieza existe.
2. El núcleo financiero debe servir a ventas y tratos de distintos sectores sin acoplarse a uno solo.
3. `Person` identifica a la persona que participa en una operación.
4. Una `Person` participa mediante una `BusinessEntity` con un rol comercial concreto.
5. El rol comercial puede ser cliente u otro papel requerido por la operación.
6. La contraparte es otra entidad de negocio, como tienda, taller o inmobiliaria.
7. `Value` representa cualquier valor intercambiable, no solo una moneda.
8. Un `Value` puede ser fiat, cripto, acciones, un activo, una propiedad, un bien o un derecho.
9. El backend decide cómo validar y aplicar cada tipo de intercambio.
10. No restrinjas el catálogo de `Value` a fiat o cripto en modelos, APIs ni UI.
11. Un balance expresa la cantidad de un `Value` asociada a una entidad.
12. Los balances pueden ser positivos o negativos según el significado del saldo.
13. Una deuda de dinero puede representarse como balance negativo de quien la debe.
14. Una unidad disponible de propiedad puede figurar en el balance de la entidad vendedora.
15. Cada operación registra ambos lados del intercambio y ajusta los balances afectados.
16. `ComparisonValue` expresa la relación acordada entre un valor origen y uno destino.
17. La comparación puede expresar cuánto de un valor se entrega por cuánto de otro.
18. `ComparisonValue` también debe admitir valores que no sean monedas.
19. Al concretar una `Transaction`, conserva un snapshot de la comparación aplicada.
20. El snapshot pertenece al hecho histórico de la transacción.
21. Nunca recalcules una transacción histórica con una comparación o tasa posterior.
22. Para iniciar el flujo, identifica `Person`, su `BusinessEntity`, su rol y la contraparte.
23. Después resuelve los `Value` y balances que intervienen en el intercambio.
24. Registra la comparación histórica que se aplicará a la operación.
25. Crea la `Transaction` y aplica los ajustes de balances de ambas partes.
26. Crea la `Invoice` asociada a la operación y sus transacciones.
27. La `Invoice` reúne las transacciones vinculadas a la operación.
28. La `Invoice` es la referencia de los pagos que liquidan el total.
29. Un `Payment` referencia la factura; no requiere vínculo directo con una transacción individual.
30. Una factura puede liquidarse mediante uno o varios pagos.
31. Si se elige un plan, asocia a la factura el plan y sus compromisos.
32. Un plan de pago puede reutilizarse en distintas operaciones.
33. La caja asigna a la factura un plan elegido entre los ofrecidos.
34. El plan debe existir y estar disponible desde el backend antes de asignarlo.
35. No presupongas cuotas iguales ni intervalos regulares en un plan.
36. Cada compromiso de cuota puede definirse por porcentaje.
37. Cada compromiso también puede fijar una cantidad con unidad `measurement`.
38. Cada compromiso puede tener fechas, vencimientos y recordatorios propios.
39. La liquidación puede admitir pagos parciales, hipoteca, swap u otros acuerdos del backend.
40. La elección y aplicación de los valores de pago se resuelve en el backend.
41. Los pagos deben admitir metadata asociada mediante una tabla meta de `payments`.
42. Esa metadata puede documentar reversiones y devoluciones.
43. Conserva imágenes o comprobantes como evidencia vinculada al pago correspondiente.
44. `payments.reconciliation` indica que ese pago usa otro medio o valor de pago pactado.
45. El medio o valor puede variar entre pagos de una misma factura, por ejemplo dólares y luego materiales o euros.
46. No interpretes `reconciliation` como omisión de una regla del plan ni como conciliación de extracto bancario.
47. Extiende el núcleo genérico con entidades específicas de cada dominio cuando haga falta.
48. Conserva genéricos valores, comparaciones, balances, transacciones y facturas entre sectores.
49. Distingue propuestas funcionales de entidades y flujos cuya implementación se verificó en el código.
50. Existen las apps -> los menus -> y submenus en la ui para separar las vistas conceptual y visualmente.
51. `ExchangePoint` (punto de intercambio) es la abstracción genérica de un contexto donde se intercambian valores o se administran operaciones relacionadas; puede representar una caja registradora, una cuenta de trading (por ejemplo, Binance), una casa de cambio o una cuenta de marketplace. Cada `ExchangePointEvent` pertenece a un `ExchangePoint` e identifica el tipo de evento, su fecha y hora, el actor cuando corresponda y la versión de su payload. Los eventos son registros de auditoría inmutables: las correcciones se agregan como eventos nuevos. Documentan el contexto y sus snapshots, pero no sustituyen transacciones, balances, invoices ni payments como registros financieros autoritativos. En los turnos de caja, el evento de cierre referencia el de apertura; las facturas y los pagos se asocian al turno mediante la pivote correspondiente, sin agregarles una FK directa al `ExchangePoint` o al evento del turno.
