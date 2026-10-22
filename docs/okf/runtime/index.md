---
type: Runtime
title: Runtime y seguridad
description: Shield como registro declarativo de permisos, lifecycle, plugins, providers, CSRF, sesión y sockets.
resource: core/security/shield/
tags: [runtime, shield, permissions, lifecycle, plugins, security, csrf]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: shield-core
    resource: core/security/shield/
    title: Implementación de Shield en el core
    author: human:elies
  - id: plugins
    resource: plugins/
    title: Plugins de infraestructura
    author: human:elies
---

# Runtime y seguridad

## Shield

`Shield` es el registro de permisos declarativos. `Shield.need` protege handlers
HTTP/HTML; `Shield.can` declara nodos de menú; `Shield.socket` documenta eventos
WebSocket. `AuthShieldApi`, `AuthShieldApp` y `AuthSocketShield` resuelven la
identidad y la autorización según el contexto.

El codebase contiene **130 llamadas** a `Shield.need`, `Shield.can` y
`Shield.socket`. El árbol de UI se declara en
[`src/app/context/menu.py`](../../../src/app/context/menu.py) con `Shield.can(...)`,
usando el contexto `ui` y metadatos de icono, ruta y nombre.

`PermissionsService` escanea API, app y addons, calcula un hash de rutas y
sincroniza el catálogo persistente. La sincronización se dispara una sola vez
tras todos los scans, para evitar row-locks concurrentes sobre `permissions`.
La tarea se cancela en shutdown (`src/lifespan/permissions.py`).

## Lifecycle

Los hooks `on_app_init`, `on_app_ready` y `on_app_shutdown` se registran en
`core/lib.hooks.lifespan`. `src/lifespan/session.py` instala el middleware de
renovación de sesión después de construir la stack Starlette;
`permissions.py` limpia la tarea de sincronización al apagar;
`system_personalization.py` añade el middleware de personalización y su context
processor.

`load_lifespan_modules()` importa recursivamente todo `.py` bajo
`src/lifespan/`, saltando los ficheros cuyo nombre empieza por `_`, y es
tolerante a fallos: un módulo roto no impide el arranque.

## Providers y plugins

`Plugin` define el contrato de inicialización/terminación. Los plugins activos
incluyen:

- `plugins/admin_core`: shell y componentes de administración.
- `plugins/media`: provider de almacenamiento multimedia.
- `plugins/redis`: bridge y `RedisProvider` para cache.
- `plugins/memcached`: bridge del provider Memcached.
- `plugins/appscheduler_cron`: provider de cron.

`CacheProvider`, `StorageProvider` y `CronProvider` son abstracciones del core;
los módulos dependen de interfaces/providers, no de conexiones ad hoc.

## CSRF, sesión y sockets

`core/security/csrf` aporta settings y middleware. El addon de session refresca
la sesión desde la UI. Los sockets se auto-registran bajo `/sio` con
`async_mode="asgi"` y, cuando usan Shield, requieren JWT durante el handshake y
especificación por evento.

## Seguridad de despliegue

Al arrancar, el backend emite el aviso:

```text
[SECURITY] MODE=PROD con COOKIE_SECURE=false: los cookies de auth (access_token)
viajan sin flag Secure. Si la app se sirve por HTTPS, define COOKIE_SECURE=true en .env.
```

El token de acceso viaja en una cookie. Si el despliegue es HTTPS y
`COOKIE_SECURE` sigue en `false`, esa cookie puede transmitirse en claro.

