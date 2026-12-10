---
type: Application Module
title: Knowledge
description: Perfil global del Actor, áreas de conocimiento, corpus global, procedencia entre documentos y promoción desde el workspace.
resource: src/modules/knowledge/
tags: [module, knowledge, promotion, provenance]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-09T00:00:00Z }
sources:
  - id: knowledge-module
    resource: src/modules/knowledge/
    title: Módulo knowledge de bah-ia
    author: human:elies
  - id: versioned-context
    resource: src/modules/knowledge/area/services.py
    title: Generación de la versión del catálogo
  - id: context-cache
    resource: ../.opencode/agents/bahia_context.py
    title: Comparación y caché local del contexto
---

# Knowledge

Base de Knowledge: perfil global del Actor, catálogo de áreas, referencias del
corpus global, relaciones de procedencia y el índice global. Knowledge es un
límite conceptual y lógico; actualmente comparte la base, la sesión y la cadena
de migraciones unificadas con Workspaces e identidad.

## Conceptos

| Submódulo | Concepto | Qué resuelve |
|---|---|---|
| `area` | `KnowledgeArea` | Carpeta `{categoría}/{área}` con su `index.md`, que define el alcance. Única por categoría y slug. Solo la administración del backend crea o edita áreas. |
| `actor` | `KnowledgeActorProfile` | Contexto global del User para futuras interacciones con Knowledge; no es un Actor contextual ni una capacidad. |
| `document` | `KnowledgeDocumentRef` | Referencia a un documento Markdown del corpus global. |
| `relation` | `KnowledgeRelation` | Procedencia y derivación entre documentos. Referencia el historial de Git, no lo sustituye. |
| `embedding` | `KnowledgeEmbedding` | Vector de un fragmento indexado del corpus global. |
| `search` | — | Búsqueda léxica y semántica con procedencia; fusiona por referencia documentos y registros de commit memo/diff y devuelve rutas. Un acierto léxico nunca se descarta porque existan resultados vectoriales; `retrieval` conserva sus valores públicos `semantic` y `lexical`. |
| `find` | — | Investigación acotada en rondas: suelo léxico determinista, semilla semántica cuando el suelo es parcial, jurado y verificación por ronda, y síntesis sobre toda la evidencia recuperada. |
| `context` | `KnowledgeContext` | Catálogo global de áreas con una versión estable derivada de categoría, slug, título y descripción; el contenido completo se entrega por MCP autorizado. |
| `command` | `KnowledgeCommand` | Valida la burbuja que abre con `$[search]`, `$[search:one]` o `$[find]` y la refina si no es parseable. |
| `promotion` | — | Propuesta y confirmación de promociones desde un workspace. |

## Áreas

Cada carpeta `{categoría}/{área}` tiene un `index.md` con frontmatter OKF que
declara su alcance: el backend compara la propuesta con esa descripción y
rechaza la promoción si no hay correlación. El área `shared` es transversal y
no es un respaldo genérico. Crear un área escribe la carpeta y su `index.md`
en Git y registra la fila del catálogo; la carpeta es canónica y la fila es
su índice derivado.

Las categorías del corpus global y de cada Workspace son `definitions`,
`workflows`, `jobs`, `reports`, `decisions` y `artifacts`. `definitions`
explica qué es un concepto o tecnología; `workflows` explica cómo se aplica en
la empresa. Los jobs viven en `jobs/{área}/{título-del-job}/index.md`.

## Comandos explícitos

El cliente envía la respuesta completa que abre con `$[search]`, `$[search:one]`
o `$[find]`; no extrae la consulta y despacha cada comando a su endpoint. El
contrato permite declarar `format="references|raw|summary|synthesis|mixed"` en
`<query>`; `area="slug"` sigue siendo opcional. `references` mantiene la salida
de referencias y extractos; `raw` devuelve documentos originales; `summary`
resume la evidencia; `synthesis` responde a la instrucción; `mixed` combina la
respuesta generada con los documentos originales. La forma de entrega es
independiente de `search`, `search:one` y `find`. Los formatos generados usan el
proveedor de síntesis configurado y citan las fuentes.

Si el comando no es parseable, el modelo clasificador guardado en Options lo
reescribe y cada intento se revalida determinísticamente, hasta
`LLM_MAX_ATTEMPTS` llamadas. Un comando que no se valida nunca busca. `/search`
admite `$[search]` y `$[search:one]`; `/find` admite `$[find]` y conserva sus
presupuestos acotados de rondas (`find_budget`) y recuperación (`search_budget`).
El `format` omitido conserva el contrato previo (`references` en search,
`synthesis` en find).

`POST /get` y la herramienta MCP `get` aceptan un lote de referencias producidas
por Knowledge para leer documentos completos o rangos de líneas. Cada referencia
se valida contra el documento Markdown global vigente; las rutas arbitrarias,
referencias de commit y documentos desactualizados no se sirven.

## Recuperación de `$[find]`

Una operación recorre un ciclo acotado —suelo léxico, planificación, rondas de
especialista, jurado y verificación— antes de una única síntesis final.

### Suelo léxico

Antes del planner, el backend ejecuta una pasada léxica determinista sobre todas
las carpetas `{categoría}/{área}` del catálogo ya autorizado; sin área explícita
cubre todas las categorías, no solo `shared`. Es una garantía del backend: no
elige destinos, no consume el presupuesto de recuperación y no se repite en
cada ronda.

- Un resultado **concluyente** —un documento que no es `index.md` y contiene
  todos los términos de contenido de la consulta, con puntuación 1.0— resuelve
  la semilla: no se gasta una búsqueda semántica.
- Un resultado **parcial** no sustituye a la semántica: la semilla del planner se
  ejecuta igual y el suelo queda como evidencia acumulada.
- Un suelo **sustantivo** impide que una aclaración del planner cierre la
  operación: el backend continúa con la evidencia ya recuperada.
- Las palabras vacías no puntúan, así que una consulta con preposiciones no
  devuelve el corpus entero; si no queda ningún término de contenido, decide el
  planner.

### Registros de commit

Los registros `commit_memo` y `commit_diff` son rastro de auditoría derivado de
Git, no contenido canónico. Solo se añaden a la evidencia cuando la búsqueda no
devolvió ningún documento sustantivo, y su extracto es el cuerpo del memo o del
diff, nunca el frontmatter. Un documento cuenta como sustantivo únicamente si es
semántico (trae fragmento vectorial) o si su acierto léxico es concluyente; un
acierto léxico parcial no suprime el rastro de auditoría. Un `read` sobre una
referencia `commit:` se rechaza en la validación con un motivo explícito: en esta
fase la evidencia de commit queda limitada a su extracto. Cuando son la única
evidencia, sí pueden satisfacer la verificación.

### Presupuesto y cierre

El presupuesto de recuperación se cobra por acción ejecutada, no por propuesta. La
semilla semántica consume cuando se ejecuta, después de validarse contra el
catálogo y de no repetir una firma. Una propuesta del especialista consume solo
cuando se valida, es única por firma y el jurado la aprueba. Una propuesta
rechazada o repetida no descuenta: se descarta y la ronda continúa con la
siguiente propuesta del mismo lote; el especialista solo se invoca de nuevo en la
ronda siguiente. Cada ronda procesa como máximo tres propuestas, y el ciclo queda
acotado por rondas, propuestas por ronda y presupuesto.

El cierre distingue tres casos: con rondas y presupuesto disponibles, un
`no_progress` del verificador se trata como `continue`; si solo queda uno de los
dos límites, la operación cierra como `budget_exhausted` con cobertura parcial;
sin ronda ni presupuesto, cierra como `no_progress`. La guarda de salida repetida
sigue la misma regla.

### Traza

La traza sigue siendo opt-in (`KNOWLEDGE_TEST_TRACE_ENABLED`) y efímera. Registra
`knowledge.search.fusion` con el desglose léxico, semántico y de commit de cada
búsqueda híbrida; `research.floor.result` con la cobertura que hizo concluyente
al suelo; `research.proposals.truncated` cuando una ronda descarta propuestas por
el tope; y `research.verification.overridden` o `research.no_progress.overridden`
cuando el backend continúa pese a un cierre prematuro. No incluye credenciales ni
razonamiento privado del modelo.

## Promoción

La promoción es una decisión del **owner** del workspace:

1. El owner propone un documento de su workspace para un área de destino.
2. El backend valida esquema OKF, correspondencia con el `index.md` del área,
   procedencia y duplicados.
3. Se muestra la propuesta con su diff y los duplicados detectados. Un
   duplicado **no** bloquea: el owner decide si la propuesta aporta algo nuevo.
4. Al confirmarla se crea un commit **separado** en el repositorio global y
   una relación que conserva el workspace, el documento y el commit de origen.

El repositorio del workspace no se toca: conserva su propio historial.

## Aprobación y capacidad administrativa

Dos reglas de configuración, ambas desactivadas por defecto:

- **aprobación adicional del owner**: una segunda confirmación además de la
  del owner del workspace;
- **capacidad `knowledge_editor`**: edición directa del corpus global. La
  administra el backend, está separada de los roles de workspace y no se
  deduce de ningún rol.

## API

`/api/v1/knowledge` expone el catálogo de áreas, sus índices y las
referencias del corpus global con su procedencia. `POST
/api/v1/knowledge/search` acepta los modos `search` y `search:one` y un formato
de entrega opcional; `POST /api/v1/knowledge/find` recibe el comando completo,
normaliza el contenido posterior a `$[find]` si hace falta y devuelve las
referencias, documentos originales, resumen o síntesis solicitados junto con su
procedencia. `POST /api/v1/knowledge/get` recupera en lote documentos o rangos
de líneas usando referencias devueltas por Knowledge. `GET
/api/v1/knowledge/context/version` es público y devuelve únicamente una versión
opaca del catálogo de áreas. La herramienta MCP `context` entrega esa misma
versión junto con categoría, slug, título y descripción de cada área, protegidos
por `knowledge.areas.read`. El script `.opencode/agents/bahia_context.py`
compara esa versión con una caché local y solo guarda una instantánea MCP si
sigue siendo la versión actual. `POST
/api/v1/knowledge/commit` es un único flujo con estados: normaliza el documento
con el modelo de lenguaje configurado —sin alterar su significado— y clasifica
el destino con el modelo clasificador guardado en Options: primero el tipo OKF
entre los promocionables y después el área entre las existentes en esa
categoría, usando la descripción de cada `index.md`. La configuración se lee
cacheada y el proveedor se reutiliza mientras el modelo y la URL base no
cambien; sin `classifier_model` guardado no hay clasificación ni proveedor
implícito. El modelo devuelve una confianza por decisión; por debajo de
`CLASSIFIER_MIN_CONFIDENCE` no escribe y la respuesta
(`status: needs_clarification`, `needs: type|area`) ofrece los tipos o las
áreas permitidas para que la persona elija y continúe la misma operación. Un
tipo confiado reemplaza el `type` del frontmatter. Una categoría sin áreas
responde `AREA_NOT_CONFIGURED`. Si la salida no cumple el esquema OKF, se
devuelve al modelo el documento anterior con los motivos estructurados
(`code`, `field`, `expected`, `actual`), hasta tres llamadas en total; al
agotarlas responde `VALIDATION_FAILED` con `details.attempts` y
`details.validation_errors`.

La operación conserva la traza del flujo: contenido original, documento
preparado, destino, confidencias, modelos, estado y commit final. `prepare`
crea o continúa la operación sin escribir en Git; `approve` escribe en Git
exactamente el snapshot persistido —nunca una copia reenviada por el
cliente— y es idempotente; `reject` descarta la escritura y conserva el
documento preparado en la traza. Antes de escribir, el backend comprueba que
el `type` del frontmatter coincida con el destino, que el área exista en esa
categoría y que su índice declare el mismo tipo, y devuelve path, commit y
referencia sin aceptar una ruta del cliente. El tipo `artifact` queda
reservado a manifiestos de recursos no textuales —imagen, audio o video— que
declaran un `resource`; el texto narrativo nunca se guarda como artefacto.
`GET` y `PUT /api/v1/knowledge/actor-profile` leen y guardan el perfil global
asociado al User autenticado; el cliente no elige el `user_id`.

## Persistencia

| Tabla | Concepto |
|---|---|
| `knowledge_areas` | `KnowledgeArea` |
| `knowledge_document_refs` | `KnowledgeDocumentRef` |
| `knowledge_relations` | `KnowledgeRelation` |
| `knowledge_embeddings` | `KnowledgeEmbedding` |
| `knowledge_actor_profiles` | `KnowledgeActorProfile` |


## Índice de commits

Cada commit confirmado en el repositorio canónico produce dos registros derivados —`memo` y un único `diff` consolidado— en tablas propias, separadas del índice Markdown. No se escriben en Git. La clave única es `(repo_ref, commit_sha, kind)` y el scope distingue `knowledge` de `workspace`. Un commit repetido en otro repositorio no colisiona. El memo indexado excluye los trailers `Bah-ia-*`; el diff conserva todos los parches y puede ocupar varios chunks vectoriales sin dejar de ser un solo registro. Un fallo de embeddings deja el registro `stale` y no revierte el commit. La reindexación explícita reconstruye desde `content_md` y es idempotente.
