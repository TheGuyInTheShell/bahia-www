---
type: Application Concept
title: Knowledge Actor profile
description: Perfil global de contexto de Knowledge, propio de un User y separado de los Actors contextuales.
resource: src/modules/knowledge/actor/
tags: [knowledge, actor, user-profile, api]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-10-23T00:00:00Z }
sources:
  - id: knowledge-actor-implementation
    resource: src/modules/knowledge/actor/
    title: Modelo, contrato y servicios del Knowledge Actor
    author: human:elies
  - id: knowledge-actor-api
    resource: src/api/knowledge/controller.py
    title: Endpoints del perfil global de Actor
    author: human:elies
---

# Knowledge Actor profile

El perfil global pertenece al User autenticado y aporta contexto para futuras
interacciones con Knowledge. Es independiente de los perfiles contextuales por
Workspace, pero no constituye identidad autenticada, permiso ni capacidad.

## Schema

| Campo | Regla |
|---|---|
| `user_id` | Derivado de la sesión; único por perfil. No se acepta desde el cliente. |
| `title` | Título no vacío, hasta 200 caracteres. |
| `knowledge_description` | Descripción no vacía de lo que sabe o hace el Actor. |

El perfil no contiene `workspace_id` ni `entry_requirements`. Su tabla,
`knowledge_actor_profiles`, usa la misma sesión, metadata SQLAlchemy y cadena
Alembic unificadas que el resto del backend.

## API

- `GET /api/v1/knowledge/actor-profile` devuelve el perfil propio o el error
  `KNOWLEDGE_ACTOR_PROFILE_NOT_FOUND` si todavía no está definido.
- `PUT /api/v1/knowledge/actor-profile` crea o actualiza el perfil propio.

La extensión dispone del contrato cliente, pero no presenta todavía un trigger
de Knowledge: la superficie de consulta de Knowledge no existe y el perfil no
añade búsqueda ni chat.

## Relación con Actors contextuales

Un User puede definir un perfil por Workspace y, por separado, este perfil
global. Los perfiles solo aportan contexto; las capacidades y autorizaciones
pertenecen al User.
