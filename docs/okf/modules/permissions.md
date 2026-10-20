---
type: Application Module
title: Permissions
description: Catálogo persistente y sincronización de permisos declarados por Shield, sin repository propio.
resource: src/modules/permissions/
tags: [module, permissions, shield, synchronization, metadata]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: permissions-module
    resource: src/modules/permissions/
    title: Módulo permissions de bah-ia
    author: human:elies
---

# Permissions

`PermissionsService` crea permisos individuales o en bulk, lista con paginación,
comprueba permisos de roles y sincroniza el registry de Shield. Calcula un hash
de rutas y tipos para evitar trabajo repetido; la sincronización puede correr en
background y usa metadata EAV bajo `meta/`.

`Permission` es el concepto persistente que materializa las declaraciones de
`Shield.need`, `Shield.socket` y permisos de UI. El proceso se inicia desde
`main.py` y conecta con [Auth](./auth.md) y [Role permissions](./role-permissions.md).

## Estructura

| Archivo | Contenido |
|---|---|
| `models.py` | `Permission(BasicBaseAsync)` — tabla `permissions` |
| `schemas.py` | `PermissionResult`, `PermissionPaginated` |
| `services.py` | `PermissionsService` |
| `const.py` | constantes del catálogo de permisos |
| `meta/` | `models.py`, `schemas.py`, `services.py` — tabla `meta_permissions` |

**No existen `repository.py` ni `repository_impl.py`.** El service accede a la
sesión directamente.

Expone `/api/v1/admin_permissions/` — ver [API](../api/).

