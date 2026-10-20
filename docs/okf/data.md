---
type: Data Architecture
title: Persistencia y modelo de datos
description: Persistencia asíncrona con SQLAlchemy sobre SQLite/Turso, 16 tablas registradas, soft-delete y una migración inicial.
resource: core/database/
tags: [data, sqlite, turso, sqlalchemy, async, migrations, soft-delete]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: db-tree
    resource: core/database/
    title: Capa de base de datos de bah-ia
    author: human:elies
---

# Persistencia

## Sesiones y drivers

`core/database/` expone dos drivers:

| Driver | Ficheros | Notas |
|---|---|---|
| PostgreSQL | `drivers/postgres/async_connection.py`, `sync_connection.py`, `base.py` | modelos base y sesiones |
| Turso | `drivers/turso/async_connection.py`, `sync_connection.py`, `connection.py` | motor embebido compatible con SQLite |

El driver activo se elige por `core/config/settings.py`, donde
`DB_DRIVER = "turso"` y `TURSO_DB_PATH = BASE_DIR / "data" / "local.db"`.
El bundle heredado describía PostgreSQL; **el backend actual corre sobre
Turso/SQLite embebido**.

`get_async_db` provee la sesión y el repository la recibe por inyección. Existe
metadata declarativa compartida y un registro de modelos importado por
`main.py` mediante `core/database/models_registry.py`, que descubre
`models.py` de forma recursiva bajo `src/modules/` y registra los modelos de
los addons.

## Modelos base

`BasicBaseAsync` aporta a las entidades principales `id`, `uid`, timestamps,
`deleted_at` e `is_deleted`, además de operaciones comunes y helpers de RLS.
`RelationBaseAsync` se usa para pivotes y tablas de metadata sin los campos de
entidad principal.

## Tablas registradas

El codebase define **15 tablas**:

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

El bundle heredado declaraba **49 tablas**; esa cifra no correspondía ni al
baseline (23 tablas) ni a `bah-ia` (15).

## Convenciones de retorno

Los repositories convierten modelos ORM a schemas Pydantic dentro de la sesión y
no dejan escapar ORM. Los services traducen ausencia o fallos a `ServiceResult`
cuando corresponde; los controllers convierten esos errores a HTTP/HTML.

## Migraciones

Alembic vive en `core/migrations/`. Existe **una sola** migración versionada:

- `versions/1ed9077763bc_initial_schema.py`

No hay migración de taxonomías ni de los módulos financieros que mencionaba el
bundle heredado.

## Nota sobre la regla de arquitectura

`src/tests/unitaries/test_architecture_guard.py` pretende impedir el acceso
directo a la base de datos desde services. **Esa invariante ya no se cumple**:
los servicios de `permissions`, `role_permissions` y `roles` reciben la sesión
y consultan el modelo directamente, sin repository. Ver
[Módulos](../modules/) y [Validación](../validation.md).

