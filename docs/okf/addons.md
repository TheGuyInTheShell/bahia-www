---
type: Runtime Extension
title: Addons de la aplicación
description: El addon automations, con dominio, runtime, nodos, triggers y API propia, y el middleware de renovación de sesión.
resource: src/addons/
tags: [addons, automations, session, runtime, sockets]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: addons-tree
    resource: src/addons/
    title: Árbol de addons de bah-ia
    author: human:elies
---

# Addons

## Automations

`src/addons/automations/` es un addon completo con dominio, modelos,
repositories, services, API, templates, partials, runtime, cache, sockets,
palettes y tests. Modela automatizaciones, versiones, templates, miembros,
ejecuciones, claims y nodos. Se registra mediante `load_addons()` y conserva la
misma frontera Shield/Service/Repository.

Su manifiesto (`manifest.py`) declara:

| Clave | Valor |
|---|---|
| `name` | `automations` |
| `version` | `0.1.0` |
| `enabled` | `True` |
| `entrypoint` | `src.addons.automations.addon` |
| `route_prefix` | `/automations` |
| `menu_extension` | `automations.menu` |
| `model_modules` | `src.addons.automations.domain.models` |

El manifiesto es además el **catálogo de nodos y triggers**: la tupla
`node_modules` es la lista canónica que el loader importa, y un módulo roto deja
el resto en pie.

### Componentes

| Subdirectorio | Contenido |
|---|---|
| `domain/` | modelos, schemas, services, repository, secrets, redaction, access, exceptions, types |
| `nodes/` | 10 componentes: `finish`, `decision`, `delay`, `retry`, `loop`, `merge`, `filter_transform`, `javascript`, `http`, `telegram` |
| `triggers/` | 4 componentes: `manual`, `cron`, `webhook`, `chat` |
| `runtime/` | engine, dispatcher, worker, queue, graph, walk, cache, expressions, idempotency, recovery, replay, results, state machine, contracts, decorator, palette, persistence, intake, handler, envelope cache, registry, decision, javascript |
| `presentation/` | `api/`, `pages/`, `partials/`, `assets/` |
| `registry/` | registro de componentes |
| `tests/` | 19 ficheros de test del addon |

### API del addon

El addon expone **25 rutas** bajo el prefijo `/api/v1/automations`:

- Catálogos: `GET /node-types`, `GET /trigger-types`, `GET /expression-functions`.
- Automatizaciones: `GET /`, `POST /` (201), `GET|PUT /{automation_id}`.
- Borrador: `GET|PUT /{automation_id}/draft`.
- Versiones: `GET /{automation_id}/versions`.
- Ciclo de vida: `POST /{automation_id}/test`, `/publish`, `/rollback`, `/enable`, `/disable`.
- Ejecuciones: `GET /{automation_id}/executions`, `GET /{automation_id}/executions/{execution_id}`,
  `GET /{automation_id}/executions/{execution_id}/nodes`, `POST /{automation_id}/executions/{execution_id}/cancel`.
- Membresía: `GET /{automation_id}/members`, `POST /{automation_id}/members` (201),
  `DELETE /{automation_id}/members/{member_user_id}` (204).
- Templates: `GET /templates`, `POST /templates` (201), `DELETE /templates/{template_id}` (204).

## Session

`src/addons/session/` aporta `SessionRefreshMiddleware` y el heartbeat de
sesión. Su instalación se realiza desde `src/lifespan/session.py`, de manera
idempotente, cuando la stack ASGI puede reconstruirse.

## Relación con el core

Los addons se descubren sin copiar su lógica al core. Pueden registrar rutas,
permisos, templates, partials y sockets; el loader conserva el lifecycle y el
contexto de la aplicación. El addon `automations` también aporta su propia
extensión de menú (`automations.menu`), que `MenuService` fusiona con el árbol
de `src/app/context/menu.py`.

