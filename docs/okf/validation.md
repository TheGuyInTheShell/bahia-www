---
type: Validation
title: Validación del estado del backend
description: Evidencia ejecutada sobre bah-ia: arranque, recolección de tests, fallos, imports rotos y pendientes operativos.
tags: [validation, pytest, startup, imports, evidence]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: pytest-run
    resource: src/tests/
    title: Suite ejecutada en el entorno local
    author: human:elies
---

# Validación

Toda la evidencia de esta página procede de ejecuciones reales en
`bah-ia/backend` con el entorno virtual `.venv` (Python 3.12). Sustituye a las
cifras heredadas del bundle anterior, que correspondían al baseline
`finance-frontiers-app`.

## Arranque de la aplicación

### Antes de la corrección

`import main` abortaba con:

```text
ModuleNotFoundError: No module named 'src.context'
```

Causa raíz: `src/modules/auth/services.py` importaba
`from src.context.consts.jwt import (...)`, pero el paquete `src.context` no
existe; las constantes reales están en `src/consts/jwt.py`.

### Después de la corrección

El import se corrigió a `from src.consts.jwt import (...)`. `import main` avanza
y registra las superficies:

```text
[auto_router_templates] Registered: class='Index' prefix='' routes=1
[auto_router_templates] Registered: class='Dashboard' prefix='/dashboard' routes=1
[auto_router_templates] Registered: class='HomeTemplate' prefix='/home' routes=1
[auto_router_templates] Registered: class='OptionsTemplate' prefix='/options' routes=5
[auto_router_templates] Registered: class='SettingsTemplate' prefix='/settings' routes=4
[auto_router_templates] Registered: class='SignTemplate' prefix='/sign' routes=1
[auto_router_templates] Registered: class='SysTemplate' prefix='/sys' routes=1
[auto_router_partials] Registered: class='AdminPartial' prefix='/partials/admin' routes=11
[auto_router_partials] Registered: class='StatsPartial' prefix='/partials/dashboard' routes=1
[auto_router_partials] Registered: class='MenuPartial' prefix='/partials/menu' routes=1
```

**Bloqueo restante:** el arranque se detiene en
`src/app/partials/options/fiat/partial.py`, que importa
`src.domain.services.fiat`:

```text
File "src\app\partials\options\fiat\partial.py", line 15, in <module>
    from src.domain.services.fiat import FiatConfigurationService
ModuleNotFoundError: No module named 'src.domain.services.fiat'
```

La aplicación **sigue sin arrancar**. La corrección del JWT desbloqueó la
carga de templates y partials, y reveló el siguiente bloqueo, que es de la
feature Fiat no portada.

## Recolección de tests

### Antes de la corrección

```text
555 tests collected, 8 errors in 20.24s
```

### Después de la corrección

```text
582 tests collected, 5 errors in 17.55s
```

Los **5 errores** restantes son:

| Test | Módulo ausente |
|---|---|
| `src/tests/integration` | `src.domain.schemas` |
| `src/tests/unitaries/domain/test_balance_calculation.py` | `src.domain.schemas.decorators` |
| `src/tests/unitaries/domain/test_comparison_calculation.py` | `src.domain.schemas.decorators` |
| `src/tests/unitaries/options/test_fiat_configuration.py` | `src.domain.exceptions.fiat` |
| `src/tests/unitaries/options/test_fiat_conversion.py` | `src.domain.services.fiat_conversion` |

Todos apuntan a la feature Fiat/Values, que no fue portada.

## Ejecución de la suite

Para ejecutar los tests que sí se recolectan, se excluyen los 5 módulos con
errores de recolección:

```text
50 failed, 531 passed, 1 skipped, 12 warnings in 103.58s
```

### Distribución de los 50 fallos

| Fichero | Fallos | Causa |
|---|---|---|
| `src/addons/automations/tests/test_editor_workspace.py` | 30 | `personalization` undefined |
| `src/addons/automations/tests/test_phase6_presentation.py` | 11 | `personalization` undefined |
| `src/tests/unitaries/admin/test_admin_partial.py` | 6 | render de partial sin `personalization` |
| `src/addons/automations/tests/test_addon_contracts.py` | 2 | falta `specs/020-automations-addon/replay-fixture.jsonl` |
| `src/tests/unitaries/test_lifespan_loader.py` | 1 | subpaquete de prueba no se carga |

### Causa raíz del grupo principal (41 fallos)

`jinja2.exceptions.UndefinedError: 'personalization' is undefined`.

`src/app/web/base.html` usa `personalization.theme` y
`personalization.palette_colors.get(...)` sin `default`. La variable la inyecta
`personalization_context_processor`, que solo se ejecuta en el pipeline de
FastAPI. Los tests que renderizan templates directamente con un entorno Jinja
propio no pasan por ese context processor, y el render aborta.

### Verificación de que los fallos son preexistentes

Se revirtió temporalmente la corrección del JWT y se ejecutaron los 4 ficheros
con fallos: el resultado fue **71 failed, 93 passed** — peor, porque la
recolección de `src/tests/integration` abortaba. Los fallos existen con y sin
la corrección: son preexistentes y estaban ocultos por el aborto de la
recolección.

## Imports rotos

Análisis estático por AST de todo el árbol: **20 sentencias de import** apuntan
a módulos inexistentes, en 11 ficheros.

### Producción (6 sentencias, 5 ficheros)

| Fichero | Import ausente |
|---|---|
| `src/modules/auth/services.py` | `src.context.consts.jwt` — **corregido** |
| `src/api/options/controller.py` | `src.domain.services.fiat` |
| `src/api/options/types.py` | `src.domain.schemas.fiat` |
| `src/app/partials/options/fiat/partial.py` | `src.domain.services.fiat` |
| `src/domain/schemas/__init__.py` | `.decorators` (relativo) |
| `src/domain/schemas/__init__.py` | `.inventory_elements` (relativo) |

### Tests (10 sentencias, 4 ficheros)

| Fichero | Imports ausentes |
|---|---|
| `test_balance_calculation.py` | `src.domain.schemas.decorators`, `src.domain.services.balance_calculation` |
| `test_comparison_calculation.py` | `src.domain.schemas.decorators`, `src.domain.services.comparison_calculation` |
| `test_fiat_configuration.py` | `src.domain.exceptions.fiat`, `src.domain.services.fiat`, `src.modules.values.repository`, `src.modules.values.repository_impl`, `src.modules.values.schemas` |
| `test_fiat_conversion.py` | `src.domain.services.fiat_conversion` |

### Scripts de desarrollo (4 sentencias, 2 ficheros)

| Fichero | Imports ausentes |
|---|---|
| `scripts/dev/diag_search_rows.py` | `src.domain.schemas.binance.ads`, `src.domain.services.binance.p2p.api`, `src.modules.binance.services` |
| `scripts/dev/e2e_settings_flow.py` | `src.modules.binance.services` |

Los scripts de `scripts/dev/` están rotos y no son ejecutables.

## Bloqueo operativo de despliegue

Al arrancar, el backend emite:

```text
[SECURITY] MODE=PROD con COOKIE_SECURE=false: los cookies de auth (access_token)
viajan sin flag Secure. Si la app se sirve por HTTPS, define COOKIE_SECURE=true en .env.
```

El token de acceso viaja en una cookie sin el flag `Secure`. Con despliegue
HTTPS y `COOKIE_SECURE=false`, esa cookie puede transmitirse en claro.

## Pendientes operativos

1. **Portar o retirar la feature Fiat.** Es el bloqueo de arranque. Requiere
   `src/domain/services/fiat.py`, `src/domain/services/fiat_conversion.py`,
   `src/domain/schemas/fiat.py`, `src/domain/exceptions/fiat.py`, el módulo
   `src/modules/values/` y los tests de dominio asociados. Alternativamente,
   retirar `src/app/partials/options/fiat/`, las rutas Fiat del controller
   `options` y sus tests.
2. **Restaurar `src/domain/schemas/__init__.py`** para que no reexporte
   `.decorators` ni `.inventory_elements`, o portar esos módulos.
3. **Corregir los 50 tests que fallan**, empezando por el `UndefinedError` de
   `personalization` (41 de 50).
4. **Restaurar `specs/020-automations-addon/replay-fixture.jsonl`**, o ajustar
   los dos tests que lo esperan.
5. **Revisar `load_lifespan_modules()`**: el test espera que cargue subpaquetes
   anidados, pero el loader actual no los encuentra.
6. **Reparar los scripts de `scripts/dev/`**, que apuntan a módulos Binance
   retirados.
7. **Fijar `COOKIE_SECURE=true`** si el despliegue usa HTTPS.
8. **Aplicar la migración** `1ed9077763bc_initial_schema.py` contra la base de
   datos de destino.

## Nota sobre el validador OKF

El validador oficial `okf_validate.py` **no está disponible** en este
repositorio: la skill `validate` no está instalada junto a la skill `okf`. La
conformidad §11 se verificó con un comprobador propio, escrito para este
bundle y reproducible. Ver [Decisiones](./decisions.md).


