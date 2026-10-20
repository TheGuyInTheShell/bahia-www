---
type: API
title: API HTTP
description: Los 8 controllers registrados bajo /api/v1 con sus 39 rutas, y las rutas bloqueadas por imports ausentes.
resource: src/api/
tags: [api, http, fastapi, routes, controllers]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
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

| Base | Controller | Rutas | Estado |
|---|---|---|---|
| `/admin_permissions` | `AdminPermissionsController` | 1 | OK |
| `/auth` | `AuthController` | 2 | OK |
| `/health` | `HealthController` | 4 | OK |
| `/openapi` | `DocController` | 3 | OK |
| `/options` | `OptionsController` | 5 | **Parcialmente bloqueado** |
| `/roles` | `RolesController` | 6 | OK |
| `/system_personalization` | `SystemPersonalizationController` | 3 | OK |
| `/users` | `UsersController` | 15 | OK |

**Total: 8 controllers, 39 rutas.** El baseline `c4d47a2` tenía 9 controllers;
se perdieron `banks` y `bank_payments`.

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
- `GET /options/fiat/main` — **bloqueada**: requiere `src.domain.services.fiat`.
- `GET /options/fiat/customs` — **bloqueada**: requiere `src.domain.schemas.fiat`.
- `GET /system_personalization/` — configuración de personalización vigente.
- `PUT /system_personalization/` — actualiza la personalización.
- `POST /system_personalization/restore` — restaura los valores por defecto.

## Seguridad y errores

Los permisos de endpoint se declaran junto a cada handler con `Shield.need`.
Los controllers resuelven el usuario actual y convierten errores de dominio a
status HTTP. La API no devuelve modelos ORM.

## Rutas bloqueadas

Dos rutas del controller `options` dependen de módulos que **no existen** en este
repositorio:

| Ruta | Import ausente | Consecuencia |
|---|---|---|
| `GET /options/fiat/main` | `src.domain.services.fiat` | El controller no puede importarse. |
| `GET /options/fiat/customs` | `src.domain.schemas.fiat` | El controller no puede importarse. |

Este import ausente es además el **bloqueo de arranque** de la aplicación: el
auto-registro de partials carga `src/app/partials/options/fiat/partial.py`, que
importa `src.domain.services.fiat`, y aborta `import main`. Ver
[Validación](../validation.md).

