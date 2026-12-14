---
type: API
title: API HTTP
description: Los controllers HTTP registrados bajo /api/v1 y sus rutas, más las rutas del addon automations.
resource: src/api/
tags: [api, http, fastapi, routes, controllers]
status: stable
generated: { by: openai/gpt-6.1-sol, at: 2026-12-14T00:00:00Z }
sources:
  - id: api-tree
    resource: src/api/
    title: Árbol de controllers de bah-ia
    author: human:elies
---

# API HTTP

`src/api/` se auto-registra bajo `/api/v1`. Cada controller usa decorators de
método, `Shield.need`, schemas de entrada/salida y services inyectados.

## Superficies

Además de HTTP, el backend monta la interfaz agnóstica de herramientas
[MCP Bahía](./mcp.md) bajo `/mcp/`, con herramientas de Knowledge y Workspaces.

| Base | Controller | Rutas | Estado |
|---|---|---|---|
| `/admin_permissions` | `AdminPermissionsController` | 1 | OK |
| `/auth` | `AuthController` | 8 | OK |
| `/health` | `HealthController` | 4 | OK |
| `/openapi` | `DocController` | 3 | OK |
| `/options` | `OptionsController` | 8 | OK |
| `/roles` | `RolesController` | 6 | OK |
| `/system_personalization` | `SystemPersonalizationController` | 3 | OK |
| `/users` | `UsersController` | 15 | OK |
| `/workspaces` | `WorkspacesController` | 28 | OK |
| `/invitations` | `InvitationsController` | 1 | OK |
| `/bahia` | `BahiaController` | 8 | OK |
| `/operations` | `OperationsController` | 1 | OK |
| `/knowledge` | `KnowledgeController` | 14 | OK |

**Total: 13 controllers, 100 rutas.** El addon `automations` añade 25 rutas más
bajo `/api/v1/automations`.

## Superficies de Workspaces

`/api/v1/workspaces` expone el ciclo de vida y todo lo que ocurre dentro del
workspace:

| Ruta | Operación |
|---|---|
| `GET /` | Lista los workspaces visibles para el usuario autenticado. |
| `POST /` | Crea un workspace; quien lo crea queda como owner. |
| `GET /{workspace_id}` | Detalle del workspace. |
| `PATCH /{workspace_id}` | Actualiza el workspace. Solo el owner. |
| `POST /{workspace_id}/archive` | Archiva el workspace: solo lectura, sin borrar. |
| `POST /{workspace_id}/restore` | Restaura un workspace archivado. |
| `POST /{workspace_id}/join` | Entra a un workspace público. |
| `GET /{workspace_id}/members` | Membresías del workspace. |
| `PUT /{workspace_id}/members/{id}/capabilities` | Ajusta capacidades de un miembro. Solo el owner. |
| `GET /{workspace_id}/membership` | Capacidades actuales y estado del onboarding. |
| `PUT /{workspace_id}/actor-profile` | Crea o actualiza el perfil contextual del Actor. |
| `GET /{workspace_id}/actor-profile` | Perfil contextual del Actor. |
| `GET /{workspace_id}/actors` | Actors visibles para dirigir mensajes. |
| `POST /{workspace_id}/invitations` | Crea una invitación de un solo canje. Solo el owner. |
| `GET /{workspace_id}/invitations` | Lista las invitaciones. Solo el owner. |
| `DELETE /{workspace_id}/invitations/{id}` | Revoca una invitación. Borrado lógico. |
| `GET /{workspace_id}/sessions` | Sesiones del usuario. |
| `POST /{workspace_id}/sessions` | Crea una sesión independiente. |
| `POST /{workspace_id}/messages` | Envía un mensaje dirigido. Exige `Idempotency-Key`. |
| `GET /{workspace_id}/messages` | Historial por cursor. |
| `GET /{workspace_id}/documents` | Referencias documentales. |
| `GET /{workspace_id}/documents/{id}` | Referencia con su procedencia. |
| `POST /{workspace_id}/documents/{id}/reindex` | Reindexación explícita. |
| `POST /{workspace_id}/search` | Búsqueda en el alcance autorizado. |
| `GET /{workspace_id}/operations` | Operaciones con su estado auditable. |
| `POST /{workspace_id}/operations/{id}/reject` | Descarta una propuesta pendiente. |

`POST /api/v1/invitations/redeem` canjea una invitación y
`GET /api/v1/operations/{id}` devuelve el estado auditable de una operación.

## Sobre de error

### Knowledge

- `POST /knowledge/search` — búsqueda guiada; el cliente elige referencias, contenido original, resumen, síntesis o respuesta mixta.
- `POST /knowledge/find` — investigación acotada con el mismo contrato de entrega.
- `POST /knowledge/get` — lectura en lote de documentos o rangos de líneas mediante referencias emitidas por Knowledge.

Los errores de dominio viajan con el sobre del contrato:

```json
{
  "error": {
    "code": "CAPABILITY_DENIED",
    "message": "...",
    "correlation_id": "...",
    "details": {}
  }
}
```

El estado HTTP se deriva del código: `403` permiso, `404` no visible, `409`
conflicto, `413` cuerpo demasiado grande, `422` validación, `429` límite de
tasa, `503` proveedor no disponible, `504` timeout.

## Rate limiting

Búsqueda, mensajes y operaciones de IA tienen límite de tasa configurable por
el servidor.

## Superficie de bahía

`/api/v1/bahia` es la superficie de solo lectura de la app bahía. Reúne
información de la base de identidad y de la base de Workspaces, y de los
repositorios del corpus.

| Ruta | Devuelve |
|---|---|
| `GET /overview` | Cifras de la plataforma. |
| `GET /workspaces` | Workspaces con miembros y sesiones activas. |
| `GET /sessions` | Sesiones abiertas con su Actor y su usuario. |
| `GET /commands` | Log de comandos entrantes, filtrable y paginado. |
| `GET /files` | Documentos Markdown del corpus. |
| `GET /files/content` | Vista previa de un documento. |
| `GET /files/history` | Revisiones de un documento. |
| `GET /files/diff` | Diff entre dos revisiones. |

Todas exigen el permiso `bahia.read` y ninguna muta datos: `POST`, `PUT` y
`DELETE` sobre estas rutas responden 405.


## Contratos por controller

### Health y documentación

- `GET /health/` — estado de salud.
- `GET /health/ping` — comprobación de vida.
- `GET /health/version` — versión de la aplicación.
- `GET /health/test-basic-shield` — prueba del registro de permisos.
- `GET /openapi/docs` — Swagger UI.
- `GET /openapi/redoc` — ReDoc.
- `GET /openapi/openapi.json` — schema OpenAPI.

### Identidad y sesión

- `POST /auth/refresh` — emite un nuevo access token.
- `GET /auth/session` — información de la sesión actual.

### Usuarios

- `GET /users/` — listado paginado.
- `POST /users/` — alta de usuario.
- `PUT /users/{user_id}` — actualización administrativa.
- `POST /users/{user_id}/deactivate` — baja lógica.
- `POST /users/{user_id}/reactivate` — reactivación.
- `POST /users/{user_id}/reset-password` — reset de contraseña.
- `GET /users/me/{meta_key}` — metadata del usuario actual.
- `PUT /users/me/{meta_key}` — escritura de metadata.
- `PUT /users/me` — actualización de perfil.
- `PUT /users/me/username` — cambio de username.
- `PUT /users/me/password` — cambio de contraseña.
- `PUT /users/me/locale` — cambio de idioma.
- `POST /users/me/2fa/setup` — inicia el setup de TOTP.
- `POST /users/me/2fa/confirm` — confirma el setup de TOTP.
- `DELETE /users/me/2fa` — desactiva 2FA.

### Roles y permisos

- `GET /roles/` — listado de roles con estadísticas.
- `PUT /roles/{role_id}` — actualización de rol.
- `DELETE /roles/{role_id}` — borrado lógico de rol.
- `GET /roles/{role_id}/permissions` — permisos asignados al rol.
- `PUT /roles/{role_id}/permissions` — sincronización masiva de permisos.
- `GET /roles/{role_id}/users` — usuarios con el rol.
- `GET /admin_permissions/` — catálogo paginado de permisos.

### Opciones y personalización

- `GET /options/` — lista de opciones.
- `POST /options/` — crea una opción.
- `PUT /options/id/{id}` — actualiza una opción.
- `GET /system_personalization/` — configuración de personalización vigente.
- `PUT /system_personalization/` — actualiza la personalización.
- `POST /system_personalization/restore` — restaura los valores por defecto.

## Seguridad y errores

Los permisos de endpoint se declaran junto a cada handler con `Shield.need`.
Los controllers resuelven el usuario actual y convierten errores de dominio a
status HTTP. La API no devuelve modelos ORM.

## Rutas bloqueadas

Ninguna. Todos los controllers registrados se importan y exponen sus rutas.
