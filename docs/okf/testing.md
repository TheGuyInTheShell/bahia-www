---
type: Engineering Practice
title: Pruebas y validación
description: Organización de la suite de bah-ia, su estado real de ejecución y las invariantes que ya no se cumplen.
resource: src/tests/
tags: [testing, pytest, architecture, validation, e2e]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: tests-tree
    resource: src/tests/
    title: Árbol de tests de bah-ia
    author: human:elies
  - id: pyproject
    resource: pyproject.toml
    title: Configuración de pytest y typecheck
    author: human:elies
---

# Pruebas y validación

## Organización

| Ruta | Contenido |
|---|---|
| `src/tests/unitaries/` | services, schemas, Shield, menú, media, roles, opciones, i18n |
| `src/tests/integration/` | `TestClient`, rutas API, navegación y flujos autenticados |
| `src/tests/integration/roles/` | `test_roles_api.py` |
| `src/tests/e2e/` | specs Playwright: `auth.spec.ts`, `system-personalization.spec.ts` |
| `core/tests/` | decoradores, auto-router, lifecycle de DB, excepciones, Shield, Turso |
| `src/addons/automations/tests/` | 19 ficheros de test del addon `automations` |

Hay **29** ficheros `test_*.py` en `src/tests` y `core/tests`, más 19 en el addon.

## Configuración

`pyproject.toml` define:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["src/tests", "core/tests", "src/addons"]
```

`asyncio_mode = "auto"` hace que los tests `async def` se ejecuten sin marcador
explícito.

## Guardas arquitectónicas

`src/tests/unitaries/test_architecture_guard.py` pretende impedir el acceso
directo a la base de datos desde services y mantener la frontera repository.
**Esa invariante ya no se cumple**: los services de `permissions`,
`role_permissions` y `roles` consultan el modelo directamente. El test sigue
existiendo y pasa, pero cubre un contrato que el código ya no respeta.

## Invariantes declaradas

- ningún controller o service contiene SQL directo — **parcialmente falsa**;
- repositories no exponen ORM — se cumple donde existe repository;
- permisos declarados se sincronizan con Shield — se cumple;
- taxonomías y slugs respetan sus validadores — **sin objeto**: no hay
  taxonomías en el código;
- OTP y secretos bancarios no se persisten en claro — **sin objeto**: no hay
  módulo bancario;
- la suite bancaria no repite débitos durante conciliación — **sin objeto**;
- los widgets se filtran por usuario y alcance — **sin objeto**: no hay
  widgets de inventario.

Estas invariantes provenían del bundle heredado, escrito para el baseline con
los módulos financieros y bancarios.

## Estado real de ejecución

Ver [Validación](./validation.md) para la evidencia completa, los 5 errores de
recolección y los 50 tests que fallan.

