---
type: Application Module
title: Options
description: Opciones key-value por contexto usadas para configuración de plataforma y personalización del sistema.
resource: src/modules/options/
tags: [module, options, configuration, personalization]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: options-module
    resource: src/modules/options/
    title: Módulo options de bah-ia
    author: human:elies
---

# Options

`Options` persiste pares configurables con contexto y nombre, en la tabla
`options`. El repository ofrece lectura, listado, creación, actualización y
eliminación; el service expone la fachada de aplicación.

## Estructura

| Archivo | Contenido |
|---|---|
| `models.py` | `Options(BasicBaseAsync)` — tabla `options` |
| `schemas.py` | `Option`, `CreateOption` |
| `repository.py` | `OptionsRepository` |
| `services.py` | `OptionsService` |

## Relaciones

- Es la persistencia de la personalización del sistema (tema, paleta y colores
  personalizados) — ver [Dominio](../domain/).
- `SystemPersonalizationService` depende de `OptionsRepository` para leer y
  guardar esa configuración.
- Expone `/api/v1/options` — ver [API](../api/).

## Nota sobre Fiat

Las rutas `/api/v1/options/fiat/main` y `/api/v1/options/fiat/customs` existen
en el controller, pero dependen de `src.domain.services.fiat` y
`src.domain.schemas.fiat`, **que no existen en este repositorio**. Esas rutas
y la UI asociada a Fiat están **bloqueadas** — ver
[Validación](../validation.md).

