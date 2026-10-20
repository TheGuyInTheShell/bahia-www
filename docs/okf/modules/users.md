---
type: Application Module
title: Users
description: Identidad, perfil, credenciales, 2FA, roles y metadata configurable por usuario.
resource: src/modules/users/
tags: [module, users, identity, otp, metadata, roles]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: users-module
    resource: src/modules/users/
    title: Módulo users de bah-ia
    author: human:elies
---

# Users

`UsersService` resuelve el usuario actual desde el JWT, crea el owner inicial,
actualiza perfil y username, cambia contraseñas, administra 2FA y expone flujos
administrativos de alta, baja, reactivación y reset de contraseña.

## Estructura

| Archivo | Contenido |
|---|---|
| `models.py` | `User(BasicBaseAsync)` — tabla `users` |
| `schemas.py` | perfil, credenciales, roles y metadata; `RSUserBasic` |
| `repository.py` | frontera de persistencia del módulo |
| `services.py` | `UsersService` |
| `hooks.py` | define el hook `user.created` para desacoplar reacciones posteriores |
| `meta/` | `models.py`, `schemas.py`, `repository.py`, `services.py` — tabla `meta_users` |

`meta/` es un submódulo con su propia frontera de repository: guarda datos
configurables por usuario, como la configuración del dashboard.

## Relaciones

Se relaciona con [Auth](./auth.md), [Roles](./roles.md),
[Permissions](./permissions.md) y [Options](./options.md).
Es consumido por el dominio para construir el menú — ver [Dominio](../domain/).
Expone 15 rutas bajo `/api/v1/users` — ver [API](../api/).

