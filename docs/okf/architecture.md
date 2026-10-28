---
type: Architecture
title: Arquitectura de BAH IA
description: Arquitectura por capas de una aplicación FastAPI con auto-registro de rutas, 7 módulos, 2 services de dominio yShield como registro declarativo de permisos.
resource: main.py
tags: [architecture, layers, modules, domain, api, ui, lifecycle, shield]
status: stable
generated: { by: opencode/deepseek-v4.1-flash, at: 2026-10-28T00:00:00Z }
sources:
  - id: main
    resource: main.py
    title: Punto de entrada de la aplicación FastAPI
    author: human:elies
  - id: core
    resource: core/
    title: Plataforma técnica (auto-routers, IoC, Shield, DB)
    author: human:elies
---

# Arquitectura

## Entrada y composición

`main.py` (133 líneas) crea la aplicación FastAPI y compone el runtime en este orden:

1. `load_lifespan_modules()` importa el lifecycle de `src/lifespan/`.
2. Se crea `app` con `lifespan=plugin_lifespan` y `version="v1.1.1"`.
3. `app.mount("/site-assets", StaticFiles(directory="public"))`.
4. `load_extensions(app)` instala extensiones y middleware.
5. Se añade `I18nMiddleware` con `get_i18n_runtime()`.
6. Se construye `Jinja2Templates` con `directory="src/app/web"` y dos context
   processors: `i18n_context_processor` y `personalization_context_processor`.
7. `auto_router_templates(prefix="", statics_path="src/app/web/out")`.
8. `auto_router_partials(prefix="/partials")`.
9. `auto_router_api(prefix="/api/v1")`.
10. `load_addons(api_prefix="/api/v1")`.
11. `auto_router_sockets(path="/sio", async_mode="asgi")`.

El hook `on_app_init` de `init_shield_permissions` importa los modelos, escanea
permisos con `Shield.scan()` en los contextos `API` y `WEB` más las fuentes de
addons, y sincroniza el catálogo persistente **una sola vez** al final, para
evitar que callbacks concurrentes compitan por los mismos row-locks de
`permissions`.

La aplicación es una composición de superficies auto-descubiertas: agregar un
controller en el árbol correcto lo hace registrable sin editar un router central.

## Capas

El flujo previsto es:

`Controller / Template / Partial → Service → Repository → AsyncSession → base SQLite/Turso`.

- `src/api` y `src/app` son las fronteras HTTP/HTML. Traducen contratos y errores,
  aplican `Shield` y dependen de services.
- `src/modules/<module>/services.py` expone operaciones de aplicación.
- `src/modules/<module>/repository.py` es la frontera de persistencia cuando el
  módulo la usa. **Solo 3 de los 7 módulos tienen `repository.py`**: `auth`,
  `media` y `options`. `permissions`, `role_permissions`, `roles` y `users`
  acceden a la base de datos desde el service.
- `src/domain` contiene las operaciones que cruzan módulos.
- `core/database` aporta modelos base, sesiones, excepciones de DB y utilidades.

## Submódulos por concepto

Un módulo que representa un modelo de datos con varios conceptos anidables se
divide en submódulos, uno por concepto, en lugar de amontonar modelos y
services en un único fichero:

```
src/modules/<name>/
├── capabilities.py     # capacidades y reglas compartidas del dominio
├── constants.py       # constantes compartidas del dominio
├── exceptions.py      # errores base compartidos
├── <concepto>/
│   ├── models.py
│   ├── schemas.py
│   ├── repository.py
│   ├── services.py
│   ├── exceptions.py
│   └── constants.py   # estados propios del concepto
└── <cross_cutting>/   # servicio transversal (p. ej. authorization)
    ├── schemas.py
    └── services.py
```

`core/database/models_registry.py` descubre `models.py` de forma recursiva
bajo `src/modules/`, así que cada submódulo registra sus modelos en su
metadata sin intervencion manual. Las reglas de capas no cambian dentro del
submódulo: el acceso a la base de datos sigue viviendo solo en su
`repository.py`.

La convención completa está en `backend/AGENTS.md`, sección *Submódulos por
concepto*.

## Áreas del repositorio

| Área | Responsabilidad | Estado |
|---|---|---|
| `core/` | plataforma técnica | IoC, auto-routers, DB, Shield, hooks, providers, i18n |
| `src/modules/` | capacidades y entidades | 7 módulos: auth, media, options, permissions, role_permissions, roles, users |
| `src/domain/` | coordinación transversal | 2 services: `menu`, `system_personalization` |
| `src/api/` | API JSON | 8 controllers bajo `/api/v1` |
| `src/app/` | UI server-rendered | 6 templates, 4 partials, menú, assets TypeScript |
| `src/addons/` | capacidades extensibles | `automations`, `session` |
| `plugins/` | integración de infraestructura | admin_core, media, redis, memcached, appscheduler_cron |
| `src/sockets/` | WebSocket | `live/` |
| `src/webhooks/` | webhooks | `in/`, `out/` |
| `src/agents/` | agentes | sin implementar |
| `src/consts/` | constantes | `jwt.py` |
| `src/globals/` | utilidades | `round_quantity.py` |

## Inyección y registro

`@Repositories(...)` y `@Services(...)` resuelven instancias desde el container
compartido. Los controllers declaran sus dependencias en la clase y no crean
repositories manualmente. El registro de fuentes de `core.lib.source` permite
que el auto-router y `Shield.scan()` descubran controllers, templates, partials
y permisos.

## Seguridad como cross-cutting concern

`Shield` registra permisos por contexto (`API`, `WEB`, `partial`, `socket`, `ui`)
y los sincroniza mediante `PermissionsService`. `AuthShieldApi` protege la API,
`AuthShieldApp` la UI y `AuthSocketShield` las conexiones/eventos de socket.
El árbol de UI se declara en [`src/app/context/menu.py`](../../src/app/context/menu.py)
mediante `Shield.can(...)`.

El codebase contiene **130 llamadas declarativas** a `Shield.need`, `Shield.can`
y `Shield.socket`.

## Trazas de depuración

`core/lib/debug/` ofrece `trace(event, **fields)` para seguir un flujo sin
acoplarlo a un dominio. Con `DEBUG_TRACE=true` cada evento se registra con sus
campos y el `correlation_id` activo; la capa HTTP liga ese identificador al de
la petición y al sobre de error. `DEBUG_TRACE_CHARS` acota el extracto que
`preview()` devuelve cuando el evento incluye contenido. Ambas variables están
apagadas por defecto: sin `DEBUG_TRACE` la llamada no escribe nada, así que
permanece en el código y se activa solo cuando hace falta depurar.

`RequestTraceMiddleware` registra siempre las peticiones que no encuentran ruta
(404/405) y las de health que no responden 2xx, con método, ruta, `Host`,
origen, `User-Agent` y estado. Es la evidencia para localizar un cliente o una
probe mal configurados aunque las rutas del servidor sean correctas. Las demás
peticiones solo se registran con `DEBUG_TRACE=true`.

## Lifecycle

`src/lifespan/` contiene tres módulos de lifecycle:

| Archivo | Hook | Efecto |
|---|---|---|
| `session.py` | `on_app_init` | instala el middleware de renovación de sesión |
| `permissions.py` | `on_app_shutdown` | cancela la sincronización pendiente de permisos |
| `system_personalization.py` | `on_app_init` | añade middleware y context processor de personalización |

## Flujos relacionados

- [Conceptos del sistema](./concepts.md)
- [Catálogo de módulos](./modules/)
- [Dominio transversal](./domain/)
- [API](./api/)
- [Frontend](./frontend/)
- [Runtime y seguridad](./runtime/)
- [Persistencia](./data.md)

