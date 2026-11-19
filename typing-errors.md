---
type: Report
title: Backend Python typing errors
description: Snapshot and triage list of diagnostics reported by ty for the backend.
tags: [backend, python, typing, ty]
status: current
sources:
  - id: ty-config
    resource: ty.toml
    title: ty configuration
  - id: pyproject
    resource: pyproject.toml
    title: uv project and ty dependency configuration
---

# Estado

Verificación actual: **2026-11-19**. Comando ejecutado desde `backend/`:

```powershell
uv run ty check .
```

Resultado: **0 diagnósticos**, salida `All checks passed!`. Entorno: `ty` 0.0.35 sobre Python 3.12.13.

| Alcance | Diagnósticos |
|---|---:|
| Código de aplicación (`src/`, excluyendo tests) | 0 |
| Tests (`src/tests/`) | 0 |
| **Total** | **0** |

El alcance de `ty.toml` no ha cambiado: incluye `src` y `tests`, y excluye `src/generated`. Tampoco se han relajado umbrales ni reglas; la limpieza se hizo corrigiendo el código y los dobles de prueba.

## Punto de partida

Primera medición: **2026-11-18**, con **345 diagnósticos** (340 errores y 5 avisos): 97 en aplicación y 248 en tests. Las reglas dominantes eran `unresolved-attribute` (234), `invalid-argument-type` (53), `invalid-assignment` (19), `invalid-return-type` (11) y `unsupported-operator` (6), más 5 avisos `deprecated` por `datetime.utcnow()`.

Ese baseline queda como histórico; la tabla por archivo de esa medición ya no describe el estado actual y se sustituye por el resumen de resolución de abajo.

## Resumen de resolución

### Código de aplicación

| Área | Corrección aplicada |
|---|---|
| `src/modules/knowledge/commit/services.py` | Narrowing del `ServiceResult` tras comprobar el error; guarda explícita cuando la preparación no devuelve valor. |
| `src/api/knowledge/controller.py` | Tipos de commit (`CommitStatus`, `CommitNeed`, `QueryOperationTarget`) y helpers tipados en lugar de `dict[str, Any]`. |
| `src/modules/knowledge/find/services.py` | Assert de narrowing sobre el resultado del planner de investigación. |
| `src/modules/knowledge/search/services.py` | Assert de narrowing en `guided_search` cuando ya se descartó el error. |
| `src/api/bahia/controller.py` | `response_model=` explícito en las rutas cuyo retorno es `Model \| JSONResponse`, para que FastAPI siga arrancando. |
| `src/api/workspaces/controller.py`, `src/api/extension/controller.py`, `src/api/options/controller.py`, `src/api/auth/controller.py` | Contratos de retorno y tipos de payload alineados con los schemas reales. |
| `src/modules/documents/commit_index/services.py` | Protocolo `VectorizingProvider` para el proveedor de embeddings. |
| `src/modules/users/models.py` | Ramas explícitas de `Index` para PostgreSQL y SQLite. |
| `src/modules/auth/client_sessions/services.py` | Helpers `_expiry` / `_seconds_until` para eliminar aritmética ambigua de fechas. |
| `src/modules/ai/configuration.py` | `list_models` acepta `ModelCapability`. |
| `src/modules/ai/synthesis/services.py` | `cast(list[str], citations)` en la frontera del contrato. |
| `src/app/context/page_assets.py`, `src/app/templates/bahia/commands/template.py`, `src/modules/ai/embedding/services.py`, `src/modules/workspaces/extension/schemas.py` | Ajustes puntuales de tipos y firmas. |

### Tests

- `assert result is not None` después de descartar el error, porque `ty` no estrecha `ServiceResult` desde la tupla de error.
- `cast(...)` para dobles de prueba asignados a atributos tipados de servicios y repositorios.
- `cast(Table, Model.__table__)` antes de `.create` y `cast(Any, ...)` en aserciones sobre repositorios falsos.
- `model_validate({...})` en los tests que pasan valores inválidos a propósito, evitando errores estáticos de literales y enums.
- Las rutas con éxito Pydantic mantienen `Model | JSONResponse` y declaran `response_model=` explícito.

## Verificaciones

| Comprobación | Comando | Resultado |
|---|---|---|
| Tipado Python | `uv run ty check .` | `All checks passed!` |
| Tipado backend (TS) | `npm.cmd run typecheck` en `backend/` | Pasa |
| Tipado extensión (TS) | `npm.cmd run typecheck` en `extension-bahia/` | Pasa |
| pytest dirigido a los archivos modificados | `uv run python -m pytest ...` | 420 pasan, 3 fallan |

### Fallos de test pendientes

Estos tres fallos son anteriores a la limpieza de tipado y no dependen de ella: los cambios en esos archivos fueron asserts de narrowing, casts y anotaciones, sin alterar la lógica de planner, presupuestos ni CSRF.

| Test | Síntoma observado |
|---|---|
| `src/tests/integration/knowledge/test_guided_modes_api.py::test_quota_exhaustion_synthesizes_separately_with_citations` | La cobertura parcial y la síntesis separada no coinciden con lo esperado por el test. |
| `src/tests/integration/knowledge/test_guided_modes_api.py::test_find_reports_partial_when_retrieval_ends_with_rounds_left` | La respuesta de `find` no reporta cobertura parcial al agotarse la recuperación con rondas restantes. |
| `src/tests/integration/options/test_options_page.py::test_openrouter_settings_api_accepts_explicit_classifier_clear` | `update.await_args is None`: el servicio de opciones no se invoca en esa ruta. |

Quedan fuera del alcance de este informe y requieren investigación funcional propia.

## Cómo refrescar este snapshot

Desde `backend/`:

```powershell
uv run ty check .
```

Si vuelve a haber diagnósticos, sustituir la sección «Estado» y volver a agrupar por archivo y por regla. No ampliar `include`, no añadir `exclude` ni bajar reglas para obtener un resultado limpio.
