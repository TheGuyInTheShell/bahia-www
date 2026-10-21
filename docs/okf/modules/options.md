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

## Alcance

`Options` es una tabla genérica clave-valor por contexto. El módulo no impone
un dominio concreto: los valores que consume hoy son los de la personalización del
sistema.

