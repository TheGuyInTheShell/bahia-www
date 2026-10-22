# Update Log

## 2026-10-21

- **Verification**: Suite E2E de navegador sobre un entorno aislado —tres
  bases propias, corpus Git propio y datos sembrados de forma determinista—
  que recorre la app bahía en el navegador: cierre a visitantes anónimos,
  rechazo por RBAC de un rol sin `bahia.read`, las cinco vistas con sus
  cifras y sus filtros, el historial de revisiones del corpus y la carga sin
  errores de consola. El límite global de peticiones del guard pasa a
  configurarse por entorno para que la suite no choque con el límite de uso.
- **Feature**: Implementada la base backend de colaboración y conocimiento
  (`001-two-chat-workspace-flow`): workspaces, membresías, actores
  contextuales, invitaciones, sesiones, mensajería dirigida, corpus
  canónico en Git con diff y fusión de tres vías, índice de embeddings,
  promoción a Knowledge y runtime de IA sobre LangGraph.
- **Persistence**: Tres almacenes independientes —identidad, workspaces y
  knowledge— con metadata, credenciales y sesión propias, y un entorno de
  Alembic por almacén.
- **API**: Cuatro superficies nuevas —`/api/v1/workspaces`,
  `/api/v1/invitations`, `/api/v1/operations` y `/api/v1/knowledge`— con 28
  rutas y el sobre de error del contrato.
- **Realtime**: Namespace de socket `/workspaces`, con la room
  `workspace:{id}` autorizada al entrar.
- **Convention**: Documentada en `backend/AGENTS.md` y en
  [Arquitectura](./architecture.md) la convención de submódulos por concepto:
  un módulo con varios conceptos anidables se divide en submódulos, cada uno
  con sus `models.py`, `schemas.py`, `repository.py` y `services.py`, en lugar
  de amontonar los modelos y los services en un único fichero.
- **Correction**: `@Repositories(OptionsRepository)` estaba aplicado a un
  `Protocol` en vez de a `PermissionsService`, lo que rompía la
  sincronización de permisos de Shield y dejaba los endpoints nuevos sin
  permiso en el catálogo.
- **Correction**: El guard arquitectónico producía falsos positivos con
  `text(`, que coincidía dentro de `context(` y `chunk_text(`. La
  comprobación usa ahora límite de palabra.
- **Correction**: El reintento con la misma clave de idempotencia buscaba un
  mensaje con identificador nulo, porque miraba si el resultado de la
  operación era `None` en vez de mirar si era un reintento.
- **Correction**: La huella de idempotencia incluía la sesión implícita, que
  se creaba en cada intento: un reintento se rechazaba como conflicto
  falso. La huella recoge ahora la petición tal como la hizo la persona.
- **Cleanup**: Retiradas del árbol las superficies de dominios ajenos al
  producto que quedaban sin controller, tabla ni servicio propio: páginas de UI
  sin servir, un partial y sus componentes de dashboard, un cliente TypeScript
  con un import ya no resoluble, sus claves de traducción y los nodos de menú
  que apuntaban a rutas inexistentes.
- **Cleanup**: Eliminados los tests de unidad que importaban módulos ausentes y
  abortaban la recolección de la suite, y 130 cachés `.pyc` huérfanas de
  proyectos retirados.
- **Correction**: `GET /api/v1/health/` reporta `bah-ia`; la marca visible de la
  UI pasa a `bah-ia`; la página raíz pasa a describir el producto actual.
- **Documentation**: Eliminado el documento de comparación con sistemas
  anteriores y retirada toda referencia a ellos del bundle. `validation.md` y
  `testing.md` reflejan la ejecución real.
- **Validation**: Recorrido completo del `quickstart.md` con las bases
  reales: entrada, onboarding del Actor, mensajería dirigida con
  idempotencia, invitación de un solo canje, edición con validación y
  commit, promoción con procedencia y archivado del workspace.

## 2026-10-20

- **Creation**: Bundle OKF completo basado en `src/`, con catálogo de módulos,
  dominio, API, frontend, runtime, persistencia, addons y pruebas.
- **Enrichment**: Arquitectura actualizada para reflejar el auto-registro de
  `main.py` y el estado real del código.
- **Validation**: Conformidad §11 verificada con un comprobador propio,
  reproducible, al no estar disponible `okf_validate.py`.

## 2026-10-05

- **Update**: Documentada la implementación real del módulo de automatizaciones
  con su runtime, sus triggers y su API de 25 rutas.
- **Validation**: Suite targeted, Playwright de componentes y lista, build y
  actualización del grafo.
- **Scope**: Se mantienen las tablas y módulos existentes; no se creó una
  migración paralela.
