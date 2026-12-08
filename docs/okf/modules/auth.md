---
type: Application Module
title: Auth
description: Autenticación web y API de primera parte con JWT, refresh tokens, PKCE, autorización de dispositivos, 2FA/TOTP y resolvers Shield.
resource: src/modules/auth/
tags: [module, auth, jwt, otp, shield, security]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-07T00:00:00Z }
sources:
  - id: auth-module
    resource: src/modules/auth/
    title: Módulo auth de bah-ia
    author: human:elies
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

OpenCode usa el Client ID Metadata Document publicado por OpenCode con
Authorization Code + PKCE S256. Sus redirect URIs se limitan a callbacks
loopback en rutas conocidas; no se habilita registro dinámico genérico.
Los metadatos OAuth del recurso MCP y del authorization server permiten que
OpenCode descubra este flujo sin configurar un token manualmente.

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
