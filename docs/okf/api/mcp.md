---
type: API
title: MCP
description: Interfaz MCP autenticada con un endpoint genérico y acceso a Knowledge filtrado por rol y área.
resource: core/lib/register/auto_router_mcp.py
tags: [api, mcp, knowledge, auth, shield]
status: stable
generated: { by: opencode/deepseek-v4.1-flash, at: 2026-12-13T00:00:00Z }
sources:
  - id: mcp-knowledge-controller
    resource: src/mcp/knowledge/controller.py
    title: Controller MCP de Knowledge
  - id: knowledge-context
    resource: src/modules/knowledge/area/services.py
    title: Catálogo versionado de áreas de Knowledge
  - id: knowledge-area-access
    resource: src/modules/knowledge/area_access/
    title: Asignación de áreas de Knowledge por rol
  - id: mcp-auth
    resource: src/api/auth/controller.py
    title: Flujos OAuth y Device Authorization
---

# MCP

## Transporte y autenticación

FastMCP publica el nombre de servidor `KnowledgeMCP` y monta un endpoint Streamable
HTTP genérico bajo `/mcp/`. Los clientes
presentan un access token Bahía como Bearer. El servidor valida la firma del
JWT HS256; Shield vuelve a comprobar en cada llamada que el token sea de tipo
access y que la sesión siga activa. Todo usuario autenticado puede invocar las
mismas herramientas MCP; el rol no habilita ni bloquea herramientas.

El endpoint publica metadatos de recurso protegido en
`/.well-known/oauth-protected-resource/mcp` y metadatos del servidor
de autorización en `/.well-known/oauth-authorization-server`. El resource
indicator canónico es el origen público de Bahía; se aceptan además el origen
sin slash final y la URL `/mcp/` para interoperar con clientes existentes.
Los metadatos anuncian Authorization Code + PKCE S256, token y revocation
endpoints y autenticación de cliente `none`, `client_secret_post` y
`client_secret_basic`.

OpenCode mantiene su Client ID Metadata Document y callbacks loopback
(`localhost` o `127.0.0.1`) en `/callback` o `/mcp/oauth/callback`. ChatGPT puede
usar CIMD HTTPS permitido por `AUTH_OAUTH_CIMD_ALLOWED_HOSTS`; Bahía verifica la
identidad del documento y exige que el callback coincida exactamente con sus
metadatos. Gemini y otros clientes confidenciales se registran mediante
`AUTH_OAUTH_CONFIDENTIAL_CLIENTS`, con secreto y callbacks exactos. No se siguen
redirects al obtener CIMD ni se habilita registro dinámico abierto.

Los clientes MCP inician sesión y confirman el acceso solicitado en Bahía.
Scope y resource indicator se validan antes de emitir un código; el canje exige
PKCE y autentica al cliente según su perfil. Los tokens emitidos quedan
restringidos a recursos MCP y Shield comprueba que la sesión siga activa. Cada
operación de Knowledge filtra por las áreas permitidas al rol actual; scopes,
Client ID, Actor y catálogo en caché no otorgan acceso. Los roles sin áreas
asignadas no reciben contenido. El flujo de dispositivo `bahia-mcp` sigue
disponible.

## Conexión desde Gemini Apps

Gemini limita a una conexión de app personalizada nueva o modificada por día. El
OAuth de Bahía completa —autorización, decisión y retorno—, pero después Gemini
consulta los detalles del servidor y falla con el código interno `13` junto al
aviso de cuota de Gemini. No es un defecto del servidor: un segundo intento el
mismo día tampoco conecta y consume la misma cuota. Los HAR de estos intentos
contienen códigos OAuth y no deben publicarse.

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
| `context` | Sesión Bahía activa | Devuelve solo las áreas asignadas al rol actual y la versión del catálogo filtrado. |
| `search` | Sesión Bahía activa | Búsqueda guiada solo en áreas asignadas; admite `search` y `search:one`, área, límite y formato de salida opcionales. |
| `find` | Sesión Bahía activa | Investigación acotada solo en áreas asignadas, con formato `references`, `raw`, `summary`, `synthesis` o `mixed`. |
| `get` | Sesión Bahía activa | Lee referencias actuales únicamente si su categoría y área siguen asignadas al rol. |

`search` conserva `references` como formato por defecto. `raw`, `summary`,
`synthesis` y `mixed` permiten que el cliente elija cómo recibir la evidencia.
`get` solo resuelve referencias del corpus global vigentes y vuelve a comprobar
la autorización del área en cada lectura; no acepta rutas arbitrarias,
referencias de commit ni documentos de Workspace. La superficie MCP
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
descripciones de áreas. La versión también cambia cuando varían las
asignaciones de áreas a roles, para invalidar contextos cacheados.

## Implementación

`src/mcp/<area>/controller.py` define un controller derivado de `MCP`.
`auto_router_mcp` agrupa sus herramientas en el endpoint genérico; cada método
publicado usa `@Tool` y declara su protección con `@Shield.need`. La ruta no
determina el rol ni la disponibilidad de herramientas. La asignación de áreas
se administra en una vista independiente de Settings, junto a Roles; la falta
de asignaciones deniega contenido por defecto.

Relacionados: [API HTTP](./index.md), [Auth](../modules/auth.md),
[Knowledge](../modules/knowledge.md).
