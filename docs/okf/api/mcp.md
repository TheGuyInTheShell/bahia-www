---
type: API
title: MCP
description: Servidores MCP explícitos, con herramientas de Knowledge y Workspace agrupadas en Bahía y autorización independiente por operación.
resource: core/lib/register/auto_router_mcp.py
tags: [api, mcp, knowledge, workspaces, auth, shield]
status: stable
generated: { by: openai/gpt-6.1-sol, at: 2026-12-14T00:00:00Z }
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
  - id: mcp-servers
    resource: main.py
    title: Declaración de servidores MCP
  - id: mcp-workspaces-controller
    resource: src/mcp/workspaces/controller.py
    title: Controller MCP de Actors, sesiones y mensajes
  - id: mcp-errors
    resource: core/lib/mcp/errors.py
    title: Sobre compartido de errores MCP
---

# MCP

## Transporte y autenticación

FastMCP publica el nombre de servidor `BahiaMCP` y monta un endpoint Streamable
HTTP genérico bajo `/mcp/`. Knowledge y Workspaces aportan herramientas al mismo
servidor; no requieren conexiones separadas. Los clientes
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
autorízalo desde `/mcps`. El alias elegido en OpenCode es independiente del
nombre público `BahiaMCP`; el cambio de nombre no modifica la URL ni OAuth.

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
referencias de commit ni documentos de Workspace. La aprobación de contribuciones
no se expone por MCP.

### Workspace, Actors y mensajería

El mismo servidor publica `workspace_list`, `actor_list`, `actor_create`,
`actor_update`, `workspace_session_list`, `workspace_session_open`,
`workspace_recipients`, `workspace_messages` y `workspace_message_send`.
La identidad procede de Shield (`request.state.mcp_user_id`), nunca de un
argumento del cliente. Los services existentes comprueban membresía actual,
propiedad de Actors/sesiones y participación en cada operación.

El envío exige sesiones explícitas y una clave idempotente. Una respuesta usa
`correlation_id` y las sesiones originales invertidas, verificadas por el backend.
La lectura desde OpenCode es bajo demanda y paginada por cursor: estas herramientas
no despiertan un agente inactivo. Los mensajes no conceden acceso documental ni
permisos de edición o promoción. La extensión de Gemini consume la misma lógica
por la API de Bahía.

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

Los controllers comparten `mcp_error(error)` y su tipo `McpErrorResult` desde
`core.lib.mcp.errors`. El helper devuelve `status`, `code`, `message` y
`status_code` directamente del `BaseError`; no mantiene un mapa de códigos.
Knowledge y Workspaces usan el mismo sobre para los errores de dominio
devueltos por sus herramientas. Los rechazos de autenticación siguen siendo
errores del transporte, no respuestas de éxito.

`main.py` declara los servidores mediante un registro tipado:

```python
servers: dict[str, MCPServerConfig] = {
    "bahia": {"name": "BahiaMCP", "path": "/mcp/"},
}
```

Cada `src/mcp/<area>/controller.py` define un controller derivado de `MCP`
y declara `mcp_server = "bahia"` (Knowledge y Workspaces lo hacen).
`auto_router_mcp(..., servers=servers, auth=...)` crea una sola instancia FastMCP
por servidor configurado y la comparte entre sus controllers. El nombre público
no depende de las clases ni del orden de descubrimiento.

Para separar otro grupo se declara una nueva clave con su nombre y endpoint
y se asignan sus controllers a esa clave. El registrador rechaza servidores
desconocidos, nombres vacíos, rutas inválidas o duplicadas y herramientas con
nombres repetidos dentro de un servidor. Dos servidores distintos pueden publicar
una herramienta con el mismo nombre. Los endpoints anidados se montan antes que
sus padres y cada servidor participa en el lifespan y exige autenticación.
No hay un servidor Reporting de producción: solo se utiliza como ejemplo en tests.
Los metadatos/challenge OAuth de la aplicación siguen configurados para Bahía en
`/mcp/`; un servidor adicional necesita revisar su descubrimiento OAuth además de
declarar su endpoint. El registrador no genera metadatos OAuth nuevos.

Cada método publicado usa `@Tool` y declara su protección con `@Shield.need`.
La ruta no
determina el rol ni la disponibilidad de herramientas. La asignación de áreas
se administra en una vista independiente de Settings, junto a Roles; la falta
de asignaciones deniega contenido por defecto.

Relacionados: [API HTTP](./index.md), [Auth](../modules/auth.md),
[Knowledge](../modules/knowledge.md).
