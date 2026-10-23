---
type: Data Architecture
title: Persistencia y modelo de datos
description: Persistencia con SQLAlchemy sobre una base local SQLite/Turso compartida por identidad, Workspaces y Knowledge.
resource: core/database/
tags: [data, sqlite, turso, sqlalchemy, async, migrations, soft-delete]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-10-23T15:30:00Z }
sources:
  - id: db-tree
    resource: core/database/
    title: Capa de base de datos de bah-ia
    author: human:elies
---

# Persistencia

## Base unificada

Identidad, Workspaces y Knowledge comparten **una base de datos**, un metadata
de SQLAlchemy y una cadena Alembic. Localmente el archivo es `data/local.db`.

| Almacén | Motor local | Contenido |
|---|---|---|
| Identidad | `data/local.db` | Usuarios, roles, permisos, opciones, media y automatizaciones. |
| Workspaces | `data/local.db` | Workspaces, membresías, actores, invitaciones, sesiones, mensajes, operaciones, auditoría y el índice del workspace. |
| Knowledge | `data/local.db` | Catálogo de áreas, referencias globales, relaciones de procedencia y el índice global. |

Los motores async y sync (este último usado por APScheduler) apuntan a la misma
base. Las fuentes `workspaces.db` y `knowledge.db` se conservan únicamente como
respaldo después de la transferencia local.

El Markdown canónico **no** está en la base: vive en repositorios Git, uno
por workspace y otro para Knowledge. La base guarda referencias, metadatos,
auditoría e índices derivados.

## Sesiones y drivers

`core/database/` expone dos drivers:

| Driver | Ficheros | Notas |
|---|---|---|
| PostgreSQL | `drivers/postgres/async_connection.py`, `sync_connection.py`, `base.py` | modelos base y sesiones |
| Turso | `drivers/turso/async_connection.py`, `sync_connection.py`, `connection.py` | motor embebido compatible con SQLite |

El driver activo se elige por `core/config/settings.py`, donde
`DB_DRIVER = "turso"` y `TURSO_DB_PATH = BASE_DIR / "data" / "local.db"`.
**El backend corre sobre Turso/SQLite embebido.**

Los repositorios comparten una dependencia async:

| Dependencia | Almacén |
|---|---|
| `get_async_db` | Identidad, Workspaces y Knowledge |

## Modelos base

`core/database/drivers/postgres/base.py` define un único registry declarativo:

| Clase | Registry | Uso |
|---|---|---|
| `VanillaBaseAsync` | `VanillaBaseAsync.metadata` | Todos los dominios. |
| `BasicBaseAsync` | `VanillaBaseAsync.metadata` | Entidades con CRUD y columnas comunes. |
| `RelationBaseAsync` | `VanillaBaseAsync.metadata` | Tablas relacionales. |

`EntityCRUDMixin` aporta a las entidades las columnas `id`, `uid`, timestamps,
`deleted_at` e `is_deleted`, y las operaciones de lectura y escritura. La
semántica es común a las entidades: el borrado es lógico y se marca
`is_deleted`.

## Registro de modelos

`core/database/models_registry.py` descubre `models.py` de forma recursiva
bajo `src/modules/`, de modo que los modelos de un submódulo anidado se
registran sin intervención manual. Todos los modelos pertenecen a
`VanillaBaseAsync.metadata`.

## Tablas registradas

**Identidad — 15 tablas**:

| Tabla | Modelo | Base |
|---|---|---|
| `users` | `User` | `BasicBaseAsync` |
| `roles` | `Role` | `BasicBaseAsync` |
| `permissions` | `Permission` | `BasicBaseAsync` |
| `role_permissions` | `RolePermission` | `RelationBaseAsync` |
| `options` | `Options` | `BasicBaseAsync` |
| `media_resources` | `MediaResource` | `BasicBaseAsync` |
| `meta_users` | `MetaUsers` | metadata de usuario |
| `meta_permissions` | metadata de permisos | EAV |
| `automations` | addon | automatizaciones |
| `automation_versions` | addon | versiones |
| `automation_templates` | addon | plantillas |
| `automation_members` | addon | membresías |
| `automation_executions` | addon | ejecuciones |
| `automation_event_claims` | addon | claims de eventos |
| `automation_node_executions` | addon | ejecución por nodo |

**Workspaces — 10 tablas**: `workspaces`, `workspace_memberships`,
`actor_profiles`, `invitations`, `chat_sessions`, `messages`, `operations`,
`audit_events`, `document_refs` y `embeddings`.

**Knowledge — 5 tablas**: `knowledge_actor_profiles`, `knowledge_areas`,
`knowledge_document_refs`, `knowledge_relations` y `knowledge_embeddings`.

## Convenciones de retorno

Los repositories convierten modelos ORM a schemas Pydantic dentro de la sesión y
no dejan escapar ORM. Los services traducen ausencia o fallos a `ServiceResult`
cuando corresponde; los controllers convierten esos errores a HTTP/HTML.

## Migraciones

La base unificada tiene un único entorno y una migración inicial:

| Entorno | Comando | Tablas |
|---|---|---|
| `core/migrations/` | `alembic upgrade head` | Identidad, Workspaces y Knowledge. |

## Nota sobre la regla de arquitectura

`src/tests/unitaries/test_architecture_guard.py` pretende impedir el acceso
directo a la base de datos desde services. **Esa invariante ya no se cumple**:
los servicios de `permissions`, `role_permissions` y `roles` reciben la sesión
y consultan el modelo directamente, sin repository. Ver
[Módulos](./modules/) y [Validación](./validation.md).
