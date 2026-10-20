---
type: Domain Vocabulary
title: Conceptos del sistema
description: "Vocabulario real de bah-ia: identidad, RBAC, opciones, personalización y automatizaciones, con los límites de lo implementado."
tags: [domain, vocabulary, rbac, identity, automation]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: modules-tree
    resource: src/modules/
    title: Módulos que definen el vocabulario
    author: human:elies
---

# Conceptos del sistema

Este documento describe **el vocabulario que el código implementa hoy**. El
sistema `bah-ia` es, en su estado actual, una plataforma de identidad,
administración, personalización y automatizaciones. No incluye un dominio
financiero: los conceptos de valores, balances, facturas y pagos **no existen**
como código y se documentan solo como delta en
[Migración y delta](./migration.md).

## User, Role y Permission

`User` es la identidad autenticada. `Role` agrupa permisos; `RolePermission`
materializa la asignación; `Permission` describe un recurso y una acción
declarados por Shield. `MetaUsers` aporta datos configurables por usuario.

Es el único modelo de dominio completo del sistema: los cuatro conceptos
existen como tabla, schema, service y contrato HTTP.

## Shield

`Shield` es el registro declarativo de permisos. Distingue contextos (`API`,
`WEB`, `partial`, `socket`, `ui`) y expone tres verbos: `need` para proteger
handlers, `can` para declarar nodos de menú y `socket` para documentar
eventos. `Permission` es su materialización persistente.

## Menu

El menú de la UI no es un concepto de negocio sino una vista derivada: se
construye cruzando el árbol estático de `src/app/context/menu.py` con los
permisos del usuario y con las extensiones de menú de los addons. `MenuService`
lo resuelve y lo cachea.

## Option

`Options` es un par clave-valor con contexto. Es la única tabla de
configuración genérica del sistema y hoy sostiene la personalización.

## System personalization

La personalización del sistema describe la apariencia de la UI: tema (`theme`),
paleta (`palette`), colores por token (`palette_colors`) y paletas propias
(`custom_palettes`). Los valores por defecto son `light` y `default`.

Vive en `Options`, la lee `SystemPersonalizationService`, la inyecta
`SystemPersonalizationMiddleware` en cada request y la expone a Jinja como la
variable `personalization`.

## Media

`MediaResource` es un recurso multimedia asociado a un usuario, con su tipo y
tamaño validados y un provider de storage que lo respalda.

## Automation

Una automatización es un grafo ejecutable. Sus conceptos asociados son:

| Concepto | Significado |
|---|---|
| `Automation` | la automatización, con su versión vigente |
| `AutomationVersion` | versión inmutable del grafo |
| `AutomationDraft` | borrador editable, separado de lo publicado |
| `AutomationTemplate` | plantilla reutilizable |
| `AutomationMember` | membresía y compartición entre usuarios |
| `AutomationExecution` | ejecución de una automatización |
| `AutomationNodeExecution` | ejecución de un nodo concreto |
| `AutomationEventClaim` | claim de un evento, para idempotencia |

El runtime distingue **nodos** (qué hacer: `decision`, `delay`, `retry`,
`loop`, `merge`, `filter_transform`, `javascript`, `http`, `telegram`,
`finish`) de **triggers** (cuándo empezar: `manual`, `cron`, `webhook`,
`chat`).

## Relaciones principales

```text
User ── Role ── RolePermission ── Permission ── Shield declaration
User ── MetaUsers
User ── MediaResource
User ── AutomationMember ── Automation ── AutomationVersion
                                ├── AutomationDraft
                                ├── AutomationTemplate
                                └── AutomationExecution ── AutomationNodeExecution
Option ── System personalization
Permission + RolePermission + menu tree ── Menu
```

## Límites del conocimiento

Este documento cubre lo verificable en el código. Los conceptos financieros
(`Value`, `ComparisonValue`, `Balance`, `BusinessEntity`, `Invoice`,
`Transaction`, `Taxonomy`, `BankPayment`) **no tienen implementación** en este
repositorio: sus módulos, tablas, endpoints y tests no existen. La
[API](./api/) y el [Frontend](./frontend/) no exponen ninguna de sus rutas.

