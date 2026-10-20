---
type: Application Module
title: Auth
description: Autenticación API y web con JWT, refresh tokens, 2FA/TOTP y resolvers Shield.
resource: src/modules/auth/
tags: [module, auth, jwt, otp, shield, security]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: auth-module
    resource: src/modules/auth/
    title: Módulo auth de bah-ia
    author: human:elies
---

# Auth

## Responsabilidad

`AuthService` autentica usuarios, hashea y verifica contraseñas, emite access y
refresh tokens, expone información de sesión y gestiona TOTP. La configuración
del autenticador puede representarse como URI y QR base64.

## Estructura

- `schemas.py`: usuarios, credenciales, tokens y requests de OTP.
- `repository.py`: lectura por username y bootstrap del owner; devuelve schemas.
- `services.py`: autenticación, tokens, sesión y OTP.
- `shields.py`: `AuthShieldApi`, `AuthShieldApp` y `AuthSocketShield`.
- `exceptions.py`: errores de autenticación, token, OTP y usuario.
- `types.py`: `SessionInfo`, `TokenData`.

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
Expone `/api/v1/auth/refresh` y `/api/v1/auth/session` — ver [API](../api/).

