---
type: Catalog
title: Módulos de aplicación
description: Catálogo de los 7 módulos que existen en src/modules/ de bah-ia, con su frontera de persistencia y su estado de ejecución.
resource: src/modules/
tags: [modules, catalog, backend]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: modules-tree
    resource: src/modules/
    title: Árbol de módulos de bah-ia
    author: human:elies
---

# Módulos de aplicación

`src/modules/` contiene **7 módulos**. El baseline `finance-frontiers-app@c4d47a2`
tenía 8; la diferencia es `banks`, que no fue portado. El detalle del delta está
en [Migración y delta](../migration.md).

## Identidad y administración

- [Auth](./auth.md) - JWT, refresh, 2FA/TOTP y resolvers Shield. **Implementado.**
- [Users](./users.md) - identidad, perfil, roles y metadata por usuario. **Implementado.**
- [Roles](./roles.md) - roles, soft-delete y consultas administrativas. **Implementado.**
- [Role permissions](./role-permissions.md) - pivote rol-permiso y sincronización masiva. **Implementado.**
- [Permissions](./permissions.md) - catálogo y sincronización de permisos Shield. **Implementado.**
- [Options](./options.md) - opciones key-value de plataforma. **Implementado.**
- [Media](./media.md) - recursos multimedia y almacenamiento. **Implementado.**

## Módulos ausentes

El baseline `finance-frontiers-app@c4d47a2` tenía **8** módulos en
`src/modules/`. En `bah-ia` hay **7**. El único módulo del baseline que no fue
portado es `banks`:

| Módulo | Baseline `c4d47a2` | Estado en `bah-ia` |
|---|---|---|
| `banks` | presente | **Ausente** — sin módulo, sin API, sin dominio bancario |

Ningún otro módulo se perdió. El baseline **no** tenía módulos `images`,
`binance`, `values` ni `persons`: esas carpetas del bundle documentado
originalmente no existían ni en el baseline ni en `bah-ia`, por lo que sus
fichas se retiraron en lugar de marcarse como ausentes.

## Frontera de persistencia por módulo

La separación service/repository **no es uniforme**. Solo estos módulos tienen
`repository.py`:

| Módulo | `models.py` | `schemas.py` | `repository.py` | `services.py` |
|---|---|---|---|---|
| `auth` | no | sí | sí | sí |
| `media` | sí | sí | sí | sí |
| `options` | sí | sí | sí | sí |
| `permissions` | sí (+ `meta/`) | sí | **no** | sí |
| `role_permissions` | sí | sí | **no** | sí |
| `roles` | sí | sí | **no** | sí |
| `users` | sí (+ `meta/`) | sí | sí | sí |

Los módulos `permissions`, `role_permissions` y `roles` **no tienen**
`repository.py` ni `repository_impl.py`: sus services acceden a la sesión
directamente. `roles` solo tiene `models.py`, `schemas.py` y `services.py`.

## Convención de implementación

Cada módulo expone schemas Pydantic y services de aplicación. La frontera de
repository existe donde el módulo la adoptó; no es un invariante del codebase.
Las operaciones que cruzan módulos viven en [`src/domain`](../domain/).

## Submódulos

Dos módulos tienen subcarpetas especializadas:

- `users/meta/`: `models.py`, `schemas.py`, `repository.py`, `services.py` — metadata
  configurable por usuario (`meta_users`).
- `permissions/meta/`: `models.py`, `schemas.py`, `services.py` — metadata EAV de
  permisos (`meta_permissions`).

