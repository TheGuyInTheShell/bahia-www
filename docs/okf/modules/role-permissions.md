---
type: Application Module
title: Role permissions
description: Pivote rol-permiso que materializa la asignación de permisos a roles, sin repository propio.
resource: src/modules/role_permissions/
tags: [module, rbac, permissions, pivot]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: role-permissions-module
    resource: src/modules/role_permissions/
    title: Módulo role_permissions de bah-ia
    author: human:elies
---

# Role permissions

`RolePermissionsService` gestiona la asignación de permisos a roles: lectura del
pivote, sincronización masiva y resolución de permisos por rol.

## Estructura

| Archivo | Contenido |
|---|---|
| `models.py` | `RolePermission(RelationBaseAsync)` — tabla `role_permissions` |
| `schemas.py` | `RSRolePermissions`, `RQSyncPermissions`, `RSPermissionDetail` |
| `services.py` | `RolePermissionsService` |

**No existen `repository.py` ni `repository_impl.py`.** El service usa la sesión
directamente e importa `Permission` y `Role` de los módulos hermanos.

## Relaciones

- Depende de [Permissions](./permissions.md) y [Roles](./roles.md).
- Es consultado por [Users](./users.md) al resolver los permisos de un usuario.
- La API expone `/api/v1/roles/{role_id}/permissions` — ver [API](../api/).
