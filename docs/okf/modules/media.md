---
type: Application Module
title: Media
description: Recursos multimedia por usuario con validación de tipo/tamaño y provider de storage.
resource: src/modules/media/
tags: [module, media, storage, validation]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: media-module
    resource: src/modules/media/
    title: Módulo media de bah-ia
    author: human:elies
---

# Media

`MediaService` valida uploads, persiste `MediaResource`, recupera recursos por
usuario y kind y elimina recursos a través de `StorageDep`. La frontera usa
schemas y excepciones de tipo no permitido, tamaño excedido o recurso ausente.
El plugin [`plugins/media`](../../../plugins/media/) aporta el provider de storage.

## Estructura

| Archivo | Contenido |
|---|---|
| `models.py` | `MediaResource(BasicBaseAsync)` — tabla `media_resources` |
| `schemas.py` | schemas del recurso y de la subida |
| `repository.py` | `MediaRepository` |
| `services.py` | `MediaService` |
| `validation.py` | validación de tipo MIME y tamaño |
| `exceptions.py` | excepciones del módulo |

El módulo sí tiene frontera de repository: `repository.py` existe y el service
delega en ella.

