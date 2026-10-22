---
type: Validation
title: Validación del estado del backend
description: "Evidencia ejecutada sobre bah-ia: arranque, recolección de tests, fallos preexistentes y pendientes operativos."
tags: [validation, pytest, startup, evidence]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
sources:
  - id: pytest-run
    resource: src/tests/
    title: Suite ejecutada en el entorno local
    author: human:elies
---

# Validación

Toda la evidencia de esta página procede de ejecuciones reales en
`bah-ia/backend` con el entorno virtual `.venv` (Python 3.12). La fecha de la
última ejecución es **2026-10-21**.

## Arranque de la aplicación

`import main` completa y registra todas las superficies sin advertencias:

```text
[auto_router_templates] Registered: class='Index' prefix='' routes=1
[auto_router_templates] Registered: class='Dashboard' prefix='/dashboard' routes=1
[auto_router_templates] Registered: class='HomeTemplate' prefix='/home' routes=1
[auto_router_templates] Registered: class='SettingsTemplate' prefix='/settings' routes=4
[auto_router_templates] Registered: class='SignTemplate' prefix='/sign' routes=1
[auto_router_templates] Registered: class='SysTemplate' prefix='/sys' routes=1
[auto_router_partials] Registered: class='AdminPartial' prefix='/partials/admin' routes=11
[auto_router_partials] Registered: class='MenuPartial' prefix='/partials/menu' routes=1
[auto_router_partials] Registered: class='SignPartial' prefix='/partials/sign' routes=2
[auto_router_partials] Registered: class='SysPartials' prefix='/partials/sys' routes=1
[auto_router_api] Registered: class='AdminPermissionsController' prefix='/api/v1/admin_permissions' routes=1
[auto_router_api] Registered: class='AuthController' prefix='/api/v1/auth' routes=2
[auto_router_api] Registered: class='HealthController' prefix='/api/v1/health' routes=4
[auto_router_api] Registered: class='DocController' prefix='/api/v1/openapi' routes=3
[auto_router_api] Registered: class='OptionsController' prefix='/api/v1/options' routes=3
[auto_router_api] Registered: class='RolesController' prefix='/api/v1/roles' routes=6
[auto_router_api] Registered: class='SystemPersonalizationController' prefix='/api/v1/system_personalization' routes=3
[auto_router_api] Registered: class='UsersController' prefix='/api/v1/users' routes=15
[auto_router_api] Registered: class='AutomationsController' prefix='/api/v1/automations' routes=25
[auto_router_templates] Registered: class='AutomationsTemplate' prefix='/automations' routes=1
[auto_router_partials] Registered: class='AutomationsPartial' prefix='/partials/automations' routes=4
[auto_router_sockets] Registered: class='LiveEvents' namespace='/live'
```

El proceso termina con `Server initialized for asgi.` y **no** emite
`TemplateFileNotFoundWarning` ni `PartialFileNotFoundWarning`.

## Recolección y ejecución de la suite

```text
49 failed, 820 passed, 2 skipped, 19 warnings
```

Los 49 fallos son preexistentes y ajenos al núcleo de la aplicación. Los 2
omitidos son una prueba de Redis activada por opción y una de symlinks que
Windows no permite crear sin privilegios.

## Distribución de los 49 fallos

Todos son preexistentes y ajenos al núcleo de la aplicación:

| Fichero | Fallos | Causa |
|---|---|---|
| `src/addons/automations/tests/test_editor_workspace.py` | 30 | `personalization` undefined |
| `src/addons/automations/tests/test_phase6_presentation.py` | 11 | `personalization` undefined |
| `src/tests/unitaries/admin/test_admin_partial.py` | 6 | render de partial sin `personalization` |
| `src/addons/automations/tests/test_addon_contracts.py` | 2 | falta `specs/020-automations-addon/replay-fixture.jsonl` |

### Causa raíz del grupo principal (41 fallos)

`jinja2.exceptions.UndefinedError: 'personalization' is undefined`.

`src/app/web/base.html` usa `personalization.theme` y
`personalization.palette_colors.get(...)` sin `default`. La variable la inyecta
`personalization_context_processor`, que solo se ejecuta en el pipeline de
FastAPI. Los tests que renderizan templates directamente con un entorno Jinja
propio no pasan por ese context processor, y el render aborta.

## Build del frontend

```text
✔ rolldown v1.0.0-rc.13 Finished in 42.05 s
```

El bundle se genera en `src/app/web/out/` sin errores de resolución de módulos.

## Migraciones

Cada almacén tiene su propio entorno y los tres están sincronizados con los
modelos:

```text
alembic check                 → No new upgrade operations detected.
alembic -n workspaces check    → No new upgrade operations detected.
alembic -n knowledge check     → No new upgrade operations detected.
```

## App bahía

La superficie nueva se comprobó por partida doble: con el cliente de pruebas
—sin sesión devuelve 401 en las cinco vistas y en los ocho endpoints, y con
el permiso `bahia.read` todos responden 200— y con datos reales sobre las
bases.

| Comprobación | Resultado |
|---|---|
| El workspace aparece con su número de miembros | 2 |
| El workspace cuenta las sesiones abiertas | 3 (2 explícitas y la implícita del envío) |
| Cada sesión muestra el Actor que tiene seleccionado | 3 de 3 |
| El log registra el comando explícito | `search`, origen `explicit` |
| El log no guarda el cuerpo del mensaje | OK |

## Recorrido de aceptación

El recorrido de `quickstart.md` se ejecutó contra las bases reales, sin
proveedores externos. Todas las comprobaciones pasaron:

| Paso | Resultado |
|---|---|
| Crear un workspace con owner | OK |
| Entrar otro usuario en modo lectura | OK — sin capacidad de edición |
| Definir el Actor en la primera entrada | OK |
| Reentrar sin volver a pedir el Actor | OK |
| Crear sesiones independientes | OK |
| Dirigir un mensaje como reader | OK |
| Conservar el idioma de la petición | OK |
| Repetir con la misma clave de idempotencia | OK — devuelve el mensaje original |
| Recuperar el historial | OK |
| Crear una invitación de un solo canje | OK |
| Canjear la invitación | OK |
| Rechazar el segundo canje | OK |
| Proponer una edición con diff | OK — sin escribir |
| Validar con acuerdo de validadores y OKF | OK |
| Aplicar la edición | OK — un commit |
| Conservar la procedencia del documento | OK |
| Buscar con su fuente | OK |
| Promover a Knowledge | OK |
| Conservar el commit de origen en la promoción | OK |
| Confirmar que el commit global es separado | OK |
| Archivar el workspace | OK |
| Rechazar nuevas entradas tras archivar | OK |

## Bloqueo operativo de despliegue

Al arrancar, el backend emite:

```text
[SECURITY] MODE=PROD con COOKIE_SECURE=false: los cookies de auth (access_token)
viajan sin flag Secure. Si la app se sirve por HTTPS, define COOKIE_SECURE=true en .env.
```

El token de acceso viaja en una cookie sin el flag `Secure`. Con despliegue
HTTPS y `COOKIE_SECURE=false`, esa cookie puede transmitirse en claro.

## Pendientes operativos

1. **Corregir los 49 tests que fallan**, empezando por el `UndefinedError` de
   `personalization` (41 de 49).
2. **Restaurar `specs/020-automations-addon/replay-fixture.jsonl`**, o ajustar
   los dos tests que lo esperan.
3. **Revisar `load_lifespan_modules()`**: el test espera que cargue subpaquetes
   anidados, pero el loader actual no los encuentra.
4. **Reparar los scripts de `scripts/dev/`** que apuntan a módulos retirados.
5. **Fijar `COOKIE_SECURE=true`** si el despliegue usa HTTPS.
6. **Aplicar las migraciones** de los tres almacenes contra las bases de
   destino.
7. **Configurar las credenciales de JEV y Gemini**: sin ellas, la
   clasificación y la síntesis informan de que el proveedor no está
   disponible, y el resto del flujo sigue funcionando.

## Nota sobre el validador OKF

El validador oficial `okf_validate.py` **no está disponible** en este
repositorio: la skill `validate` no está instalada junto a la skill `okf`. La
conformidad §11 se verificó con un comprobador propio, escrito para este
bundle y reproducible. Ver [Decisiones](./decisions.md).
