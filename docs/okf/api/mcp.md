---
type: API
title: MCP
description: Interfaz MCP autenticada con un endpoint genérico y autorización por herramienta.
resource: core/lib/register/auto_router_mcp.py
tags: [api, mcp, knowledge, auth, shield]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-09T00:00:00Z }
sources:
  - id: mcp-knowledge-controller
    resource: src/mcp/knowledge/controller.py
    title: Controller MCP de Knowledge
  - id: knowledge-context
    resource: src/modules/knowledge/area/services.py
    title: Catálogo versionado de áreas de Knowledge
  - id: mcp-auth
    resource: src/api/auth/controller.py
    title: Flujos OAuth y Device Authorization
---

# MCP

## Transporte y autenticación

FastMCP monta un endpoint Streamable HTTP genérico bajo `/mcp/`. Los clientes
presentan un access token Bahía como Bearer. El servidor valida la firma del
JWT HS256; Shield vuelve a comprobar en cada llamada que el token sea de tipo
access, que la sesión siga activa y que el rol conserve el permiso requerido.

El endpoint publica metadatos de recurso protegido en
`/.well-known/oauth-protected-resource/mcp` y metadatos del servidor
de autorización en `/.well-known/oauth-authorization-server`. OpenCode descubre
OAuth mediante Client ID Metadata Documents (CIMD), Authorization Code + PKCE
S256 y callbacks loopback (`localhost` o `127.0.0.1`) en `/callback` o
`/mcp/oauth/callback`. Los callbacks remotos no se aceptan.

OpenCode inicia sesión en Bahía en el navegador; después vuelve a su callback
local con un código de un solo uso y lo canjea en `/api/v1/auth/token`. El
servidor admite el Client ID publicado de OpenCode y no habilita registro
dinámico genérico. El flujo de dispositivo `bahia-mcp` sigue disponible para
clientes que lo usen directamente. Los tokens emitidos a OpenCode sólo pueden
autorizar recursos MCP; las rutas API regulares los rechazan.

## Conexión local desde OpenCode

Desde PowerShell, inicia el backend con `URL` igual al origen donde escucha
Uvicorn. Esto mantiene los metadatos OAuth en el puerto correcto:

```powershell
cd backend
$env:URL = "http://127.0.0.1:8001"
uv run uvicorn main:app --reload --host 127.0.0.1 --port 8001
```

Configura el servidor remoto de OpenCode con `http://127.0.0.1:8001/mcp/` y
autorízalo desde `/mcps`.

## Herramientas

| Herramienta | Permiso | Comportamiento |
|---|---|---|
| `context` | `knowledge.areas.read` | Devuelve la versión y el catálogo global de áreas para que el agente forme consultas con su alcance y descripción. |
| `search` | `knowledge.documents.read` | Búsqueda guiada en Knowledge global; admite `search` y `search:one`, área, límite y formato de salida opcionales. |
| `find` | `knowledge.documents.read` | Investigación acotada en Knowledge global con formato `references`, `raw`, `summary`, `synthesis` o `mixed`. |
| `get` | `knowledge.documents.read` | Lee en lote documentos o rangos de líneas mediante referencias devueltas por `search` o `find`. |

`search` conserva `references` como formato por defecto. `raw`, `summary`,
`synthesis` y `mixed` permiten que el cliente elija cómo recibir la evidencia.
`get` solo resuelve referencias del corpus global vigentes; no acepta rutas
arbitrarias, referencias de commit ni documentos de Workspace. La superficie MCP
no expone herramientas de Workspace, Actors, mensajería ni aprobación de
contribuciones.

`GET /api/v1/knowledge/context/version` es público y devuelve únicamente el
hash opaco del catálogo. El script portable
`.opencode/agents/bahia_context.py check`
compara esa versión con la caché local; si está desactualizada, el agente obtiene
el catálogo actualizado mediante la herramienta `context` autenticada y lo
guarda con `.opencode/agents/bahia_context.py save <archivo-json>`. El script
deriva la URL desde la configuración MCP de OpenCode; otros clientes pueden
proporcionar `BAHIA_CONTEXT_URL` con la URL completa de
`/api/v1/knowledge/context/version`. El endpoint público no expone nombres ni
descripciones de áreas.

## Implementación

`src/mcp/<area>/controller.py` define un controller derivado de `MCP`.
`auto_router_mcp` agrupa sus herramientas en el endpoint genérico; cada método
publicado usa `@Tool` y declara su permiso con `@Shield.need`. La ruta no
determina el rol: Shield autoriza cada herramienta para el User autenticado.

Relacionados: [API HTTP](./index.md), [Auth](../modules/auth.md),
[Knowledge](../modules/knowledge.md).
