---
type: Application Module
title: Options
description: Opciones key-value por contexto usadas para configuración de plataforma y personalización del sistema.
resource: src/modules/options/
tags: [module, options, configuration, personalization]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-11T00:00:00Z }
sources:
  - id: options-module
    resource: src/modules/options/
    title: Módulo options de bah-ia
    author: human:elies
  - id: options-oauth-profile-ui
    resource: src/api/options/controller.py
    title: Panel de configuración OAuth confidencial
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
un dominio concreto; entre sus consumidores están la personalización del
sistema y la configuración de modelos de IA.

La configuración OpenRouter vive en el par `ai/openrouter` como JSON no
secreto, gestionado por `AIConfigurationService`; `OPENROUTER_API_KEY` no se
persiste. El servicio crea los defaults sólo al faltar la opción, por lo que
lecturas posteriores conservan las ediciones administrativas.

La misma opción guarda `commit_normalizer_mapping`, el mapeo entre el JSON del
modelo de lenguaje y el campo `document` del contrato. La configuración se
cachea en el driver activo (Redis o Memcached) y se invalida al guardarla, para
que una normalización no dependa de leer la tabla en cada petición.

El panel también administra perfiles confidenciales OAuth de Gemini y
Perplexity mediante `ConfidentialOAuthClientService`; estos perfiles no se
guardan en la tabla genérica `options`. Bahía genera los identificadores y el
secreto, lo cifra al persistirlo y solo entrega el valor en la respuesta de
creación. ChatGPT permanece en el flujo CIMD público, sin secreto.

