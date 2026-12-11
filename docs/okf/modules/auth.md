---
type: Application Module
title: Auth
description: Autenticación web y API con JWT, OAuth PKCE para clientes MCP públicos y confidenciales, autorización de dispositivos, 2FA/TOTP y resolvers Shield.
resource: src/modules/auth/
tags: [module, auth, jwt, otp, shield, security]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-10T00:00:00Z }
sources:
  - id: auth-module
    resource: src/modules/auth/
    title: Módulo auth de bah-ia
    author: human:elies
  - id: oauth-client-auth
    resource: src/api/auth/controller.py
    title: Autorización OAuth de clientes MCP
  - id: oauth-client-validation
    resource: src/api/auth/helpers.py
    title: Resolución y autenticación de clientes OAuth
---

# Auth

## Responsabilidad

`AuthService` autentica usuarios, hashea y verifica contraseñas, emite access y
refresh tokens, expone información de sesión y gestiona TOTP. La autenticación
web conserva cookies HttpOnly. Los clientes públicos usan Authorization Code
con PKCE o Device Authorization, canjean Bearer tokens y rotan/revocan su
sesión API; no reciben ni guardan la contraseña del User. Ningún flujo de auth
selecciona Workspace ni Actor. La configuración del autenticador puede
representarse como URI y QR base64.

OpenCode conserva su Client ID Metadata Document público y callbacks loopback
en rutas conocidas. Otros clientes públicos pueden usar Client ID Metadata
Documents HTTPS alojados únicamente en `AUTH_OAUTH_CIMD_ALLOWED_HOSTS`
(predeterminados: `chatgpt.com,opencode.ai`); el documento debe identificarse a
sí mismo y declarar la URI exacta de callback. No se aceptan redirecciones HTTP
externas ni se sigue un redirect al descargar metadatos.

Los clientes confidenciales de MCP se registran mediante
`AUTH_OAUTH_CONFIDENTIAL_CLIENTS`, un objeto JSON de configuración indexado por
Client ID con `client_secret`, `redirect_uris` exactas y
`token_endpoint_auth_method` (`client_secret_post` o `client_secret_basic`).
Los secretos deben tener al menos 32 caracteres aleatorios y se configuran
fuera del repositorio. Para Gemini, se registra allí el Client ID, un secreto
aleatorio y la URI copiada desde su configuración; los mismos valores se
introducen en el cliente Gemini. La autorización conserva Authorization Code + PKCE S256;
el endpoint anuncia métodos `none`, `client_secret_post` y
`client_secret_basic`, y valida el secreto en canje, renovación y revocación.

Bahía muestra una confirmación antes de autorizar a cualquier cliente MCP. El
scope se limita a `knowledge.documents.read` y el resource indicator se valida
contra el origen configurado de Bahía. Todos los tokens MCP quedan restringidos
a recursos MCP; cada herramienta sigue comprobando permisos actuales mediante
Shield. No se habilita registro dinámico abierto ni un client ID concede
capacidades por sí solo.

La extensión usa Authorization Code + PKCE S256 y guarda sus tokens separados
de la configuración del backend. `/authorize` continúa por el formulario web
existente cuando falta sesión y sólo admite redirect URI exacta de la allowlist.
Los orígenes `chrome-extension://` también se limitan mediante
`AUTH_EXTENSION_ORIGINS`; no se confía en cualquier extensión instalada.
La aprobación de dispositivos exige una sesión User, decisión explícita y
validación CSRF. Los clientes públicos reciben access Bearer corto, refresh
rotativo y revocación registrada; se persisten hashes de los secretos.

## Estructura

- `schemas.py`: usuarios, credenciales, tokens y requests de OTP.
- `repository.py`: lectura por username y bootstrap del owner; devuelve schemas.
- `services.py`: autenticación, tokens, sesión y OTP.
- `shields.py`: `AuthShieldApi`, `AuthShieldMCP`, `AuthShieldApp` y `AuthSocketShield`.
- `exceptions.py`: errores de autenticación, token, OTP y usuario.
- `types.py`: `SessionInfo`, `TokenData`.
- `client_grants/`: persistencia y ciclo de vida de códigos PKCE y
  autorizaciones de dispositivo para clientes públicos.
- `client_sessions/`: persistencia y rotación/revocación de sesiones API.

El módulo **no tiene `models.py`**: el modelo `User` vive en
[Users](./users.md), y el repository de auth lee ese modelo.

## Corrección aplicada

`services.py` importaba `from src.context.consts.jwt import (...)`, pero la ruta
real de las constantes es `src/consts/jwt.py` y **no existe ningún paquete
`src.context`**. El import roto provocaba
`ModuleNotFoundError: No module named 'src.context'` al importar cualquier cosa
que tocara auth, y por tanto impedía el arranque completo de la aplicación.

El import se corrigió a `from src.consts.jwt import (...)`. Ver
[Validación](../validation.md) para la evidencia del antes y el después.

## Relaciones

Depende de [Users](./users.md), [Roles](./roles.md) y [Permissions](./permissions.md).
Los resolvers son usados por `main.py` durante el escaneo de permisos.
Expone `/api/v1/auth/refresh` y `/api/v1/auth/session` para la sesión web, más
`/api/v1/auth/authorize`, `/device/code`, `/device/verify`, `/token` y `/revoke`
para clientes API — ver [API](../api/).

`AuthShieldMCP` no hereda el bypass de permisos habilitado para la API en modo
desarrollo: toda herramienta MCP exige Bearer de tipo access, sesión vigente y
permiso de rol.
