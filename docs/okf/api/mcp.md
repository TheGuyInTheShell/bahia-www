---
type: API
title: MCP Knowledge
description: Interfaz MCP autenticada para consultar el corpus global de Knowledge.
resource: src/mcp/knowledge/controller.py
tags: [api, mcp, knowledge, auth, shield]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-07T00:00:00Z }
sources:
  - id: mcp-knowledge-controller
    resource: src/mcp/knowledge/controller.py
    title: Controller MCP de Knowledge
  - id: mcp-auth
    resource: src/api/auth/controller.py
    title: Flujos OAuth y Device Authorization
---

# MCP Knowledge

## Transporte y autenticación

FastMCP monta el endpoint Streamable HTTP bajo `/mcp/knowledge`. Los clientes
presentan un access token Bahía como Bearer. El servidor valida la firma del
JWT HS256; Shield vuelve a comprobar en cada llamada que el token sea de tipo
access, que la sesión siga activa y que el rol conserve el permiso requerido.

El flujo de autorización de dispositivo admite `bahia-mcp`: la persona inicia
sesión en Bahía y aprueba o deniega la solicitud en la interfaz web. El cliente
canjea el código aprobado en `/api/v1/auth/token`. La aprobación no se realiza
desde MCP. El servidor MCP todavía no publica metadatos de authorization-server
ni registro dinámico; el flujo de dispositivo es el mecanismo disponible para
obtener el Bearer y no implica compatibilidad completa con el descubrimiento
OAuth de todos los clientes MCP.

## Herramientas

| Herramienta | Permiso | Comportamiento |
|---|---|---|
| `search` | `knowledge.documents.read` | Búsqueda guiada en Knowledge global; admite `search` y `search:one`, área opcional y un máximo de 50 resultados. |

La búsqueda entrega referencias y extractos del corpus autorizado. El cliente
no proporciona rutas de almacenamiento ni recibe acceso a conversaciones o
documentos de Workspace. La superficie MCP actual no expone herramientas de
Workspace, Actors, mensajería ni aprobación de contribuciones.

## Implementación

`src/mcp/<endpoint>/controller.py` define un controller derivado de `MCP`.
`auto_router_mcp` descubre estos controllers recursivamente; cada método
publicado usa `@Tool` y debe declarar permiso con `@Shield.need`.

Relacionados: [API HTTP](./index.md), [Auth](../modules/auth.md),
[Knowledge](../modules/knowledge.md).
