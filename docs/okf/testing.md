---
type: Engineering Practice
title: Pruebas y validación
description: Organización de la suite de bah-ia, su estado real de ejecución y las invariantes declaradas.
resource: src/tests/
tags: [testing, pytest, architecture, validation, e2e]
status: stable
generated: { by: opencode/minimax-m3.1-flash-free, at: 2026-10-21T18:00:00Z }
sources:
  - id: tests-tree
    resource: src/tests/
    title: Árbol de tests de bah-ia
    author: human:elies
  - id: pyproject
    resource: pyproject.toml
    title: Configuración de pytest y typecheck
    author: human:elies
  - id: e2e-environment
    resource: src/tests/e2e/setup_e2e.py
    title: Preparo del entorno E2E aislado
    author: human:elies
---

# Pruebas y validación

## Organización

| Ruta | Contenido |
|---|---|
| `src/tests/unitaries/` | services, schemas, Shield, menú, media, roles, opciones, i18n |
| `src/tests/integration/` | `TestClient`, rutas API, navegación y flujos autenticados |
| `src/tests/integration/roles/` | `test_roles_api.py` |
| `src/tests/e2e/` | specs Playwright: `auth.spec.ts`, `system-personalization.spec.ts`, `bahia.spec.ts` |
| `src/tests/e2e/setup_e2e.py` | preparo del entorno E2E: migraciones, siembra y corpus Git |
| `core/tests/` | decoradores, auto-router, lifecycle de DB, excepciones, Shield, Turso |
| `src/addons/automations/tests/` | 19 ficheros de test del addon `automations` |

## Configuración

`pyproject.toml` define:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["src/tests", "core/tests", "src/addons"]
```

`asyncio_mode = "auto"` hace que los tests `async def` se ejecuten sin marcador
explícito.

## Suite E2E (Playwright)

La suite de navegador corre sobre un entorno **aislado**: no toca las bases
de desarrollo. `.env.e2e` declara sus propias rutas de SQLite, su propia raíz
de corpus Git y un `MODE=TEST` con RBAC real — el atajo de `DEVELOPMENT`
sigue apagado, así que los permisos se resuelven contra la base sembrada.

| Pieza | Ruta | Qué hace |
|---|---|---|
| Configuración | `playwright.config.ts` | carga `.env.e2e` y arranca el servidor con el preparo delante |
| Preparo | `src/tests/e2e/setup_e2e.py` | borra el entorno, aplica la cadena unificada de Alembic, siembra y construye el corpus Git |
| Datos | `.env.e2e` | ruta de la base, corpus, credenciales de los dos roles de prueba |

El preparo corre **antes** del servidor: `webServer.command` encadena
`setup_e2e.py` y `uvicorn`, de modo que la app nunca lee una base a medio
preparar.

Lo que siembra:

- **Identidad**: rol `owner` (nivel 1) con `bahia.read` y rol `reader` (nivel
  5) sin él. El `reader` conserva el permiso de `home` para que su sesión
  exista sin abrir la app bahía: sin él, su única ruta sería un bucle de
  redirección entre `/home` y `/sign/in`.
- **Workspaces**: un workspace activo (`Taller de pruebas`, 2 miembros, 2
  sesiones) y uno archivado (`Archivo histórico`, 1 miembro, 1 sesión); tres
  sesiones abiertas con su Actor —una cerrada a propósito— y cinco entradas
  del log de comandos.
- **Corpus Git**: un repositorio por workspace y el global de Knowledge, con
  varias revisiones por documento para que el historial y el diff tengan
  contenido real.

Ejecución:

```sh
npm run test:e2e                     # suite completa
npm run test:e2e -- src/tests/e2e/bahia.spec.ts
```

El límite global de peticiones del guard (`core/security/guards/settings.py`)
se ajusta con `GUARD_RATE_LIMIT`: la suite dispara muchas peticiones desde la
misma IP y no debe chocar con el límite de uso.

### Cobertura de la app bahía

`src/tests/e2e/bahia.spec.ts` recorre la app como la recorre una persona:
el cierre a quien no ha iniciado sesión, el rechazo por RBAC de un rol sin
`bahia.read`, las cinco vistas con sus datos y sus filtros, la ausencia de
controles de mutación y la carga sin errores de consola ni respuestas 4xx.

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
- las contraseñas de los usuarios nunca se persisten en claro — se cumple;
- las extensiones y la CLI configuran su propio destino — fuera del backend.

## Estado real de ejecución

```text
49 failed, 776 passed, 2 skipped, 12 warnings
```

El desglose de los 49 fallos preexistentes y su causa raíz están en
[Validación](./validation.md).

La suite de Playwright: `bahia.spec.ts` pasa sus 11 casos. Los dos casos de
`system-personalization.spec.ts` fallan porque la ruta `/options/personalization`
no existe en el backend: fallan igual contra el entorno de desarrollo, así que
son previos a la suite E2E aislada.

## Cobertura de la feature de colaboración

| Área | Ficheros |
|---|---|
| Metadata compartido por identidad, Workspaces y Knowledge | `unitaries/workspaces/test_database_isolation.py` |
| Autorización por User | `unitaries/workspaces/test_authorization.py` |
| Invitaciones de un solo canje | `unitaries/workspaces/test_invitations.py` |
| Onboarding del Actor | `unitaries/workspaces/test_actor_onboarding.py` |
| Mensajería e idempotencia | `unitaries/workspaces/test_messaging.py` |
| Auditoría redactada | `unitaries/workspaces/test_audit_redaction.py` |
| Reconciliación Git/DB | `unitaries/workspaces/test_reconciliation.py` |
| Repositorio Git y fusión | `unitaries/documents/test_git_service.py` |
| Propuesta, validación y edición | `unitaries/documents/test_document_services.py` |
| Índice de embeddings | `unitaries/documents/test_index_sync.py` |
| Promoción a Knowledge | `unitaries/knowledge/test_promotion.py` |
| Intención y precedencia de comandos | `unitaries/ai/test_intent_resolution.py` |
| Herramientas allowlisted | `unitaries/ai/test_tools.py` |
| Proveedores y reintentos | `unitaries/ai/test_providers.py` |
| Runtime del grafo | `unitaries/ai/test_graph_runtime.py` |
| Prompts e idioma | `unitaries/ai/test_prompts_and_language.py` |
| Alcance negativo del MVP | `unitaries/test_mvp_scope.py` |
| Contrato HTTP | `integration/workspaces/test_workspaces_api.py`, `integration/workspaces/test_contract.py` |
