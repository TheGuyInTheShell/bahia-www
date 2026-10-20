---
type: Migration
title: Migración y delta contra el baseline
description: Qué se conservó, qué se perdió y qué se añadió al pasar de finance-frontiers-app@c4d47a2 a bah-ia, y qué queda bloqueado.
tags: [migration, delta, baseline, scope]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: baseline
    resource: https://github.com/finance-frontiers-app
    title: Baseline local finance-frontiers-app en c4d47a2
    author: human:elies
---

# Migración y delta contra el baseline

El baseline es `finance-frontiers-app` en el commit `c4d47a2`
("chore: establish migration baseline"), disponible en disco junto a este
repositorio. Este documento **no** describe `finance-frontiers-app`: describe
qué cambió al llegar a `bah-ia`.

## Delta de estructura

| Superficie | Baseline `c4d47a2` | `bah-ia` actual | Cambio |
|---|---|---|---|
| Módulos en `src/modules/` | 8 | **7** | −1 (`banks`) |
| Controllers en `src/api/` | 9 | **8** | −2 (`banks`, `bank_payments`) |
| Ficheros de template | 8 | **7** | −1 (`binance`) |
| Services en `src/domain/services/` | 1 (`menu`) + 10 bancarios | **2** | −10 bancarios, +1 personalización |
| Tablas definidas | 23 | **15** | −8 |
| Addons | `automations`, `session` | `automations`, `session` | sin cambio |

## Conservado

Los 7 módulos de identidad y administración se portaron íntegros:

- `auth`, `users`, `roles`, `role_permissions`, `permissions`, `options`, `media`.
- `automations`, con su dominio, runtime, nodos, triggers y API de 25 rutas.
- `session`, `media`, middleware, plugins y extensions del core.
- Shield, CSRF, i18n y el auto-registro de `main.py`.

## No portado

| Elemento | Estado | Nota |
|---|---|---|
| módulo `banks` | **Ausente** | Sin módulo, sin API, sin dominio bancario, sin templates servidos. |
| `bank_payments` y `banks` (API) | **Ausente** | 2 controllers del baseline. |
| dominio bancario | **Ausente** | Los 10 services de `src/domain/services/banks/` del baseline no existen. |
| UI de bancos | **Servida en disco, sin controller** | `src/app/web/pages/banks/` (3 HTML) y `src/app/assets/ts/pages/banks/` (4 TS) siguen en el árbol. |
| UI de finanzas e inventario | **Servida en disco, sin controller** | `finance/index.html` y 7 páginas `inventory/`. |

## Retirado

- **Binance standalone.** El baseline tenía `src/app/templates/binance/`,
  7 páginas HTML, 4 assets TS y `src/domain/types/binance/` (6 ficheros). Todo
  eso se retiró de `bah-ia`. No fue una decisión de esta migración: el bundle
  heredado ya lo declaraba como excluido. Ver [Decisiones](./decisions.md).
- **Dominio financiero.** `values`, `comparison_values`, `business_entities`,
  `balances`, `invoices`, `transactions`, `taxonomies`, `measurements`,
  `persons` y `transactions_buffer` no existen. El bundle heredado los
  documentaba como 22 módulos; esa cifra nunca correspondió al baseline, que
  tenía 8.

## Añadido en `bah-ia`

| Elemento | Descripción |
|---|---|
| `system_personalization` | Controller API (3 rutas), service de dominio, middleware, context processor y página de UI. |
| `options` (UI) | Template de opciones con 5 rutas y partial de Fiat. |
| `src/agents/`, `src/webhooks/` | Directorios declarados, sin implementación. |
| Driver Turso | `core/database/drivers/turso/`, activo por defecto (`DB_DRIVER = "turso"`). |

## Migración de esquema

Existe **una** migración versionada:
`core/migrations/versions/1ed9077763bc_initial_schema.py`.

El bundle heredado mencionaba una migración inicial
`a1b2c3d4e5f6_initial_finance_frontier_schema.py` y una segunda de taxonomías.
Ninguna de las dos existe con ese nombre; la migración real tiene otro
identificador y cubre el esquema actual.

## Base de datos

El bundle heredado describía PostgreSQL como destino. El backend actual usa
**Turso** (SQLite embebido) con `TURSO_DB_PATH = data/local.db`. La decisión
de no usar PostgreSQL no está documentada en el código.

## Estado de la migración

La migración de código está incompleta en un aspecto verificable: **la
aplicación no arranca**. El bloqueo es la feature Fiat, ausente en el árbol.
Ver [Validación](./validation.md).

