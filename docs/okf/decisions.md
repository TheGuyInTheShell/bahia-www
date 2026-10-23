---
type: Decision
title: Decisiones confirmadas
description: Criterios de arquitectura y de documentación que rigen el estado actual de bah-ia, incluidas las correcciones aplicadas.
tags: [decisions, scope, database, automation, documentation]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
sources:
  - id: code
    resource: src/
    title: Código de bah-ia
    author: human:elies
---

# Decisiones confirmadas

## Base de datos

El destino es una base de datos unificada: identidad, Workspaces y Knowledge
usan `VanillaBaseAsync.metadata`, `data/local.db` y una migración inicial,
`8ec5e109aee8_unified_database_initial_schema.py`.

El motor local activo es **Turso** (SQLite embebido en `data/local.db`). El
driver PostgreSQL sigue disponible y usa un único `DB_NAME`. Las bases locales
anteriores de Workspaces y Knowledge se conservan como respaldo después de
copiar sus filas.

## Identidad y seguridad

`roles`, `users` y `auth` son la base de identidad del sistema, incluidos
session, CSRF y Shield.

La sincronización del catálogo de permisos se dispara **una sola vez** al final
de todos los scans, en lugar de en el callback de cada scan: los callbacks
concurrentes compiten por los mismos row-locks de `permissions` y `asyncpg`
lanza `TimeoutError`. El comentario en `main.py` documenta el porqué.

## Automations

El addon `automations` es parte del destino y se conserva con su runtime
completo: 10 nodos, 4 triggers, 25 rutas de API y 19 ficheros de test. Su
manifiesto es el **catálogo canónico** de componentes: la tupla `node_modules`
es la lista que el loader importa, y un módulo roto deja el resto en pie.

## Corrección aplicada: import de JWT

`src/modules/auth/services.py` importaba `from src.context.consts.jwt import (...)`.
El paquete `src.context` no existe en el repositorio; las constantes están en
`src/consts/jwt.py`.

El import se corrigió a `from src.consts.jwt import (...)`. Esta era la causa
raíz que impedía el arranque completo de la aplicación, y la que abortaba la
recolección de la suite de tests.

## Retirada de superficies ajenas al producto

Se retiraron del árbol las superficies que pertenecían a dominios que no forman
parte de `bah-ia` y que no tenían controller, tabla ni servicio propio: páginas
de UI sin servir, un partial y sus componentes de dashboard, un cliente
TypeScript con un import ya no resoluble, sus claves de traducción y los nodos
de menú que apuntaban a rutas inexistentes.

También se retiraron los tests de unidad que importaban módulos ausentes y
abortaban la recolección de la suite.

El nombre del servicio reportado por `GET /api/v1/health/` pasó a `bah-ia` y
la marca visible de la UI a `bah-ia`.

## Documentación

Este directorio contiene el bundle OKF interoperable del backend. El bundle
documenta el estado **verificado** del código, no el estado esperado: cada
catálogo distingue entre lo implementado, lo ausente y lo bloqueado.

El bundle **no** compara con ningún sistema anterior. El documento que hacía
esa comparación se eliminó: documentar por delta obligaba a mantener vivo un
árbol de conceptos que ya no existe en el producto.

### Correcciones aplicadas al bundle

| Corrección | Motivo |
|---|---|
| `okf_version` de `0.1` a `0.2` | Las reglas cargadas son v0.2; `timestamp` se sustituye por `generated`. |
| `modules/roles.md` recreado | Contenía el literal `probe`: no era un concepto válido ni cumplía §11. |
| `modules/images.md` eliminado | El módulo `images` no existe en `bah-ia`. |
| `modules/role-permissions.md` creado | El bundle lo enlazaba, pero el fichero no existía. |
| Enlaces rotos corregidos | 34 enlaces internos apuntaban a ficheros inexistentes. |
| Cifras sustituidas | 22 módulos, 49 tablas, 608 tests y 9 controllers no correspondían al código. |

### Validador propio

El validador oficial `okf_validate.py` no está disponible: la skill `validate`
no está instalada junto a la skill `okf` en `.agents/skills/`. La conformidad §11
se verificó con un comprobador propio, escrito para este bundle y
reproducible, que valida:

1. Todo `.md` no reservado tiene un bloque de frontmatter YAML parseable.
2. Todo frontmatter tiene un campo `type` no vacío.
3. `index.md` y `log.md` cumplen la estructura de §8 y §9.
4. Los enlaces internos apuntan a ficheros existentes.
