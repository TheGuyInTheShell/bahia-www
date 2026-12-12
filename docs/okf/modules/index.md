---
type: Catalog
title: Módulos de aplicación
description: Catálogo de los módulos que existen en src/modules/ de bah-ia, con su frontera de persistencia y su estado de ejecución.
resource: src/modules/
tags: [modules, catalog, backend]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-11T00:00:00Z }
sources:
  - id: modules-tree
    resource: src/modules/
    title: Árbol de módulos de bah-ia
    author: human:elies
---

# Módulos de aplicación

`src/modules/` contiene módulos de identidad y de producto. Cada módulo
con varios conceptos anidables se divide en submódulos, uno por concepto,
con sus `models.py`, `schemas.py`, `repository.py` y `services.py`.

## Identidad y administración

- [Auth](./auth.md) - JWT, refresh, 2FA/TOTP y resolvers Shield. **Implementado.**
- [Users](./users.md) - identidad, perfil, roles y metadata por usuario. **Implementado.**
- [Roles](./roles.md) - roles, soft-delete y consultas administrativas. **Implementado.**
- [Role permissions](./role-permissions.md) - pivote rol-permiso y sincronización masiva. **Implementado.**
- [Permissions](./permissions.md) - catálogo y sincronización de permisos Shield. **Implementado.**
- [Options](./options.md) - opciones key-value de plataforma. **Implementado.**
- [Media](./media.md) - recursos multimedia y almacenamiento. **Implementado.**

## Producto

- [Workspaces](./workspaces.md) - workspaces, membresías, actores contextuales, invitaciones, sesiones, mensajes, operaciones, auditoría y documentos. **Implementado.**
- [Knowledge](./knowledge.md) - Actor global, áreas, corpus global, procedencia y promoción. **Implementado.**
- [Knowledge area access](./knowledge-area-access.md) - asignación de áreas del corpus global de Knowledge a roles para el acceso MCP. **Implementado.**
- [Knowledge Actor](./knowledge-actor.md) - perfil global de contexto por User y API propia. **Implementado.**
- [Documents](./documents.md) - corpus canónico en Git: lectura, propuesta, edición, fusión e índice. **Implementado.**
- [AI](./ai.md) - runtime de operaciones: clasificación, herramientas, síntesis y embeddings. **Implementado.**
- [CommandLog](./command-log.md) - registro de los comandos entrantes, con origen y estado. **Implementado.**
- [Knowledge Traces](./knowledge-traces.md) - traza efímera y autenticada por ejecución de comandos de Knowledge. **Implementado.**
- [Bahía](./bahia.md) - app de observabilidad: resumen, workspaces, comandos, usuarios y corpus. **Implementado.**

## Frontera de persistencia por módulo

La separación service/repository **no es uniforme**. Solo estos módulos tienen
`repository.py`:

| Módulo | `models.py` | `schemas.py` | `repository.py` | `services.py` |
|---|---|---|---|---|
| `auth` | no (sí en `confidential_clients/`) | sí | sí | sí |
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

Cada módulo de producto con varios conceptos se divide en submódulos, uno por
concepto, con su propio `models.py`, `schemas.py`, `repository.py` y
`services.py`:

| Módulo | Submódulos |
|---|---|
| `workspaces` | `workspace`, `membership`, `actor`, `invitation`, `session`, `message`, `operation`, `audit`, `document`, `embedding`, `command`, `search`, `recovery`, `authorization` |
| `knowledge` | `actor`, `area`, `area_access`, `document`, `relation`, `embedding`, `promotion` |
| `documents` | `git`, `search`, `proposal`, `edit`, `index` |
| `ai` | `providers`, `commands`, `classifier`, `synthesis`, `embedding`, `tools`, `graph` |
| `auth` | `client_grants`, `client_sessions`, `confidential_clients` |

Los submódulos que tienen metadata propia también tienen `exceptions.py` y
`constants.py`. El padre guarda lo transversal: capacidades, códec de cursores,
errores base y el service de autorización.
