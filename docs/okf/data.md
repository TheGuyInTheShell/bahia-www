---
type: Data Architecture
title: Persistencia y modelo de datos
description: Persistencia asíncrona con SQLAlchemy sobre SQLite/Turso, tres almacenes independientes, soft-delete y migraciones por almacén.
resource: core/database/
tags: [data, sqlite, turso, sqlalchemy, async, migrations, soft-delete]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
sources:
  - id: db-tree
    resource: core/database/
    title: Capa de base de datos de bah-ia
    author: human:elies
---

# Persistencia

## Tres almacenes

El backend mantiene **tres bases de datos** con credenciales, sesiones y
metadata propias. Ninguna comparte tablas con otra.

| Almacén | Motor local | Contenido |
|---|---|---|
| Identidad | `data/local.db` | Usuarios, roles, permisos, opciones, media y automatizaciones. |
| Workspaces | `data/workspaces.db` | Workspaces, membresías, actores, invitaciones, sesiones, mensajes, operaciones, auditoría y el índice del workspace. |
| Knowledge | `data/knowledge.db` | Catálogo de áreas, referencias globales, relaciones de procedencia y el índice global. |

En local son tres archivos bajo `backend/data/`, ignorados por Git. En
producción son recursos Turso separados, con credenciales propias.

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

Cada almacén tiene su sesión y su engine:

| Dependencia | Almacén |
|---|---|
| `get_async_db` | Identidad |
| `get_async_workspaces_db` | Workspaces |
| `get_async_knowledge_db` | Knowledge |

## Modelos base

`core/database/drivers/postgres/base.py` define tres registries declarativos
independientes y una mezcla de CRUD compartida:

| Clase | Registry | Uso |
|---|---|---|
| `VanillaBaseAsync` | `VanillaBaseAsync.metadata` | Identidad. |
| `WorkspacesBasicBaseAsync` | `WorkspacesBaseAsync.metadata` | Workspaces. |
| `KnowledgeBasicBaseAsync` | `KnowledgeBaseAsync.metadata` | Knowledge. |

`EntityCRUDMixin` aporta a las tres las columnas `id`, `uid`, timestamps,
`deleted_at` e `is_deleted`, y las operaciones de lectura y escritura. La
semántica es la misma en los tres almacenes: el borrado es lógico y se marca
`is_deleted`.

## Registro de modelos

`core/database/models_registry.py` descubre `models.py` de forma recursiva
bajo `src/modules/`, de modo que los modelos de un submódulo anidado se
registran sin intervención manual. Cada modelo pertenece a un registry: la
pertenencia la decide la clase base de la que hereda.

## Tablas registradas

**Identidad — 15 tablas**, cubiertas por una única migración versionada:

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

**Knowledge — 4 tablas**: `knowledge_areas`, `knowledge_document_refs`,
`knowledge_relations` y `knowledge_embeddings`.

## Convenciones de retorno

Los repositories convierten modelos ORM a schemas Pydantic dentro de la sesión y
no dejan escapar ORM. Los services traducen ausencia o fallos a `ServiceResult`
cuando corresponde; los controllers convierten esos errores a HTTP/HTML.

## Migraciones

Cada almacén tiene su propio entorno de Alembic porque una cadena de
revisiones se aplica a una sola base:

| Entorno | Comando | Cadena |
|---|---|---|
| `core/migrations/` | `alembic upgrade head` | Identidad. |
| `core/migrations_workspaces/` | `alembic -n workspaces upgrade head` | Workspaces. |
| `core/migrations_knowledge/` | `alembic -n knowledge upgrade head` | Knowledge. |

`core/database/migration_env.py` comparte la resolución de URL, el registro de
modelos y la configuración del contexto entre los tres entornos.

## Nota sobre la regla de arquitectura

`src/tests/unitaries/test_architecture_guard.py` pretende impedir el acceso
directo a la base de datos desde services. **Esa invariante ya no se cumple**:
los servicios de `permissions`, `role_permissions` y `roles` reciben la sesión
y consultan el modelo directamente, sin repository. Ver
[Módulos](./modules/) y [Validación](./validation.md).
