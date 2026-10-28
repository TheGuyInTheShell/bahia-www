---
type: Application Module
title: Documents
description: "Corpus canónico en Git: repositorios por workspace, lectura con procedencia, propuesta de edición, fusión de tres vías e índice."
resource: src/modules/documents/
tags: [module, git, markdown, merge, index]
status: stable
generated: { by: opencode/deepseek-v4.1-flash, at: 2026-10-26T00:00:00Z }
sources:
  - id: documents-module
    resource: src/modules/documents/
    title: Módulo documents de bah-ia
    author: human:elies
---

# Documents

El Markdown canónico vive en repositorios Git: uno por workspace y otro
compartido para Knowledge. La base de datos guarda referencias, metadatos e
índices derivados; Git es la fuente de verdad.

## Taxonomía

Knowledge y cada Workspace comparten seis categorías:
`definitions`, `workflows`, `jobs`, `reports`, `decisions` y `artifacts`.
Cada categoría se subdivide por área semántica; `shared` es el área
transversal inicial. Cada carpeta `{categoría}/{área}` tiene su propio
`index.md`.

- `definitions` contiene definiciones formales, conceptos, manuales y
  playbooks: explica qué es algo.
- `workflows` describe cómo se aplica un concepto o tecnología en la empresa.
- Los jobs son memoria de trabajo y viven en
  `jobs/{área}/{título-del-job}/index.md`.

## Conceptos

| Submódulo | Qué resuelve |
|---|---|
| `git` | Operaciones Git sobre un repositorio: escritura atómica, diff, fusión de tres vías y commit. |
| `search` | Lectura y búsqueda del corpus, con la procedencia de cada resultado. |
| `proposal` | Propuesta de edición y su validación. |
| `edit` | Aplicación de una propuesta validada. |
| `index` | Sincronización del índice de embeddings. |

## Invariantes

- **Un commit por operación.** Una mutación aceptada produce exactamente un
  commit; una fallida, cero.
- **Escritura atómica.** El contenido va a un temporal dentro del mismo
  repositorio y se renombra encima del destino. Nunca queda a medias.
- **HEAD verificado.** Se comprueba la revisión esperada justo antes de
  confirmar; si el repositorio ya avanzó, el commit se rechaza.
- **Commits serializados.** Un lock por repositorio evita dos commits
  concurrentes sobre el mismo árbol.
- **Rutas acotadas.** Se rechazan las rutas absolutas, las que suben con
  `..` y las que resuelven fuera de la raíz, incluidos los symlinks
  externos. La comprobación es de lexicalización: no toca el filesystem.

## Fusión de tres vías

Si el HEAD avanzó desde la revisión sobre la que se propuso el cambio, se
intenta la fusión por líneas:

- los tramos que cambiaron en un solo lado se aplican;
- dos inserciones en el mismo punto son un conflicto: el orden no es
  determinable;
- si los tramos se solapan, se conserva el estado actual y se devuelve el
  diff del conflicto para reformular.

## Propuesta y validación

Proponer **no escribe**. La propuesta lleva su diff, se puede descartar sin
tocar el repositorio y su aplicación es un paso distinto.

Validar exige acuerdo de JEV y LLM: si discrepan, o si uno no está
disponible, no se escribe nada y se devuelven motivos accionables. A ese
acuerdo se suman las comprobaciones deterministas: esquema OKF,
correspondencia con el `index.md` del área y alcance de la ruta.

## Commits

El autor efectivo del commit es el usuario autenticado. La procedencia
viaja en trailers que Git conserva:

```
Bah-ia-User: Ana
Bah-ia-Actor: Analista
Bah-ia-Session: 100
Bah-ia-Operation: op-1
Bah-ia-Source: reports/daily.md
```

## Índice

El índice es derivado y su actualización es **síncrona**: dentro de la misma
petición que confirma el commit. Si la indexación falla, el documento
permanece confirmado y el índice queda `stale`. Reindexar requiere una
petición explícita y los resultados nunca se anuncian frescos antes de estar
indexados.


## Índice derivado de commits y manifiestos

El índice Markdown y el índice de commits son proyecciones separadas del mismo historial Git. El primero indexa documentos canónicos; el segundo indexa `memo` y `diff` de cada commit y nunca se escribe en el repositorio.

Un recurso no Markdown se representa con un manifiesto `.md` que declara `type`, `title`, `description` y un `resource` estable. El binario no se guarda en el corpus y el manifiesto no infiere análisis del recurso.

La preparación de vectores antes del commit no es buscable. Solo después de confirmar Git se publica el índice Markdown y se indexan memo/diff. Un fallo de provider deja el índice afectado `stale`.
