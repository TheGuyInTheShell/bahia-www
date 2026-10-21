---
type: Engineering Practice
title: Pruebas y validación
description: Organización de la suite de bah-ia, su estado real de ejecución y las invariantes declaradas.
resource: src/tests/
tags: [testing, pytest, architecture, validation, e2e]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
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
- las contraseñas de los usuarios nunca se persisten en claro — se cumple;
- las extensiones y la CLI configuran su propio destino — fuera del backend.

## Estado real de ejecución

```text
49 failed, 776 passed, 2 skipped, 12 warnings
```

El desglose de los 49 fallos preexistentes y su causa raíz están en
[Validación](./validation.md).

## Cobertura de la feature de colaboración

| Área | Ficheros |
|---|---|
| Aislamiento de las tres bases | `unitaries/workspaces/test_database_isolation.py` |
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
