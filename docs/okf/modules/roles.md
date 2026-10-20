---
type: Application Module
title: Roles
description: Módulo de roles con modelo, schemas y service; sin frontera de repository propia.
resource: src/modules/roles/
tags: [module, roles, rbac, soft-delete]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: roles-module
    resource: src/modules/roles/
    title: Módulo roles de bah-ia
    author: human:elies
---

# Roles

`RolesService` administra el ciclo de roles: alta, consulta paginada, actualización,
desactivación y borrado lógico. El módulo es la base del RBAC junto a
[Permissions](./permissions.md) y [Role permissions](./role-permissions.md).

## Estructura

| Archivo | Contenido |
|---|---|
| `models.py` | `Role(BasicBaseAsync)` — tabla `roles` |
| `schemas.py` | `RSRole`, `RQUpdateRole`, `RSRoleWithStats`, `RSRoleWithStatsListPaginated` |
| `services.py` | `RolesService` |

**No existen `repository.py` ni `repository_impl.py`.** El service accede a la
sesión directamente; el modelo `Role` importado en `models.py` se usa junto con
`Permission` y `RolePermission` para calcular estadísticas por rol.

## Relaciones

- Persiste en la tabla `roles`, con `BasicBaseAsync` (soft-delete, `uid`, RLS).
- Se enlaza con [Users](./users.md) para asignar y consultar usuarios por rol.
- Consume el catálogo de [Permissions](./permissions.md) al resolver permisos.
- La API expone `/api/v1/roles` — ver [API](../api/).

## Nota sobre el bundle heredado

Esta ficha fue recreada. La versión anterior del bundle OKF contenía un archivo
`roles.md` con el contenido literal `probe`, que no era un concepto válido ni
cumplía §11 de OKF. Ver [Validación](../validation.md).

