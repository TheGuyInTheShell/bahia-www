---
type: Application Module
title: Workspaces
description: Workspaces, membresías, actores contextuales, invitaciones, sesiones, mensajes, operaciones, auditoría y documentos del workspace.
resource: src/modules/workspaces/
tags: [module, workspaces, membership, messaging, audit]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
sources:
  - id: workspaces-module
    resource: src/modules/workspaces/
    title: Módulo workspaces de bah-ia
    author: human:elies
---

# Workspaces

Base de Workspaces: un almacén independiente con credenciales y sesión
propias. Contiene los datos relacionales del producto; el Markdown
canónico vive en Git.

## Conceptos

| Submódulo | Concepto | Qué resuelve |
|---|---|---|
| `workspace` | `Workspace` | Espacio público o privado con owner, objetivos, visibilidad y modo de acceso. Archivar lo deja en solo lectura sin borrar nada. |
| `membership` | `WorkspaceMembership` | Participación de un User con sus capacidades. Registro único por User y Workspace. |
| `actor` | `ActorProfile` | Contexto del User dentro del Workspace: título, descripción de conocimiento y requisitos de entrada. No es identidad ni permiso. |
| `invitation` | `Invitation` | Invitación de un solo canje. Solo se persiste el hash del token. |
| `session` | `ChatSession` | Conversación lógica e independiente, con su propio Actor contextual. |
| `message` | `Message` | Mensaje dirigido entre sesiones, persistido antes de emitir el evento. |
| `operation` | `Operation` | Operación con estado visible y clave de idempotencia por usuario. |
| `audit` | `AuditEvent` | Registro append-only de decisiones y mutaciones, con metadatos redactados. |
| `document` | `DocumentRef` | Referencia a un documento Markdown canónico: ruta, commit, hash y estado del índice. |
| `embedding` | `Embedding` | Vector de un fragmento indexado. Es derivado. |
| `search` | — | Búsqueda en el alcance autorizado, con la procedencia de cada fragmento. |
| `recovery` | — | Reconciliación entre Git y la base por operation ID y hash de contenido. |
| `authorization` | — | Resuelve identidad y capacidades por User. |

## Autorización

La autorización se resuelve por **User autenticado** y sus capacidades. El
Actor aporta contexto al modelo y nunca concede permisos: su descripción no
cambia el resultado de ninguna comprobación, y un Actor de otro User o de otro
Workspace se rechaza como suplantación.

| Capacidad | Quién la tiene | Qué habilita |
|---|---|---|
| `read` | todos los miembros | Leer documentos e historial, y dirigir mensajes a otros Actors. |
| `edit` | editores y owner | Proponer y aplicar cambios en el Markdown del workspace. |
| `promote` | owner | Llevar contenido del workspace a Knowledge global. |
| `owner` | solo el creador | Administrar el workspace, sus miembros y archivarlo. |
| `knowledge_editor` | administración del backend | Edición directa del corpus global. Desactivada por defecto y separada de los roles de workspace. |

Participar en una conversación no concede edición ni promoción.

## Invitaciones

Una invitación es un recurso de un solo canje: el token vence, se revoca y se
canjea una sola vez. El canje es atómico —un `UPDATE` condicional sobre la
invitación es el punto de exclusión— y crea la membresía en la misma
transacción. Los errores de canje no revelan quién usó el token.

## Idempotencia

Cada mutación que exige `Idempotency-Key` abre una `Operation`. Repetir la
misma clave con el mismo cuerpo devuelve el resultado guardado; repetirla con
otro cuerpo es un conflicto (`IDEMPOTENCY_KEY_REUSED`).

## API

`/api/v1/workspaces` expone el ciclo de vida, las membresías, el contexto de
Actor, las invitaciones, las sesiones, los mensajes, los documentos, la
búsqueda y las operaciones. `/api/v1/invitations/redeem` canjea una
invitación y `/api/v1/operations/{id}` devuelve el estado auditable de una
operación.

El namespace de socket es `/workspaces`: la room `workspace:{id}` se autoriza
al entrar, comprobando la membresía del usuario.

## Persistencia

| Tabla | Concepto |
|---|---|
| `workspaces` | `Workspace` |
| `workspace_memberships` | `WorkspaceMembership` |
| `actor_profiles` | `ActorProfile` |
| `invitations` | `Invitation` |
| `chat_sessions` | `ChatSession` |
| `messages` | `Message` |
| `operations` | `Operation` |
| `audit_events` | `AuditEvent` |
| `document_refs` | `DocumentRef` |
| `embeddings` | `Embedding` |

La base de Workspaces no comparte tablas, credenciales ni sesión con la base
de identidad ni con la base de Knowledge.
