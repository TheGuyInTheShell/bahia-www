---
type: Application Module
title: Bahía
description: "App de observabilidad del backend: resumen, workspaces, comandos, usuarios con su Actor activo y explorador del corpus."
resource: src/app/templates/bahia/
tags: [module, bahia, observability, read-only]
status: stable
generated: { by: opencode/minimax-m3.1-flash-free, at: 2026-10-21T18:00:00Z }
sources:
  - id: bahia-app
    resource: src/app/templates/bahia/
    title: App bahía de bah-ia
    author: human:elies
  - id: bahia-e2e
    resource: src/tests/e2e/bahia.spec.ts
    title: Suite E2E de la app bahía
    author: human:elies
---

# Bahía

`bahia` es **una app más** de la aplicación, como `settings` u `options`. No
es un apartado de administración: el acceso lo resuelve el RBAC y un rol con
el permiso `bahia.read` ve la app entera. No hay una vista por rol.

Sus cinco vistas son de **solo lectura**: ninguna crea workspaces, no edita
documentos y no toca permisos.

## Vistas

| Ruta | Qué muestra |
|---|---|
| `/bahia` | Cifras de la plataforma, workspaces, últimos comandos y sesiones abiertas. |
| `/bahia/workspaces` | Workspaces con su número de miembros y de sesiones abiertas. |
| `/bahia/commands` | Log de los comandos entrantes, filtrable. |
| `/bahia/users` | Una fila por sesión abierta, con su Actor seleccionado. |
| `/bahia/files` | Explorador del corpus: listado, vista previa, historial y diff. |

## Dónde vive el código

| Pieza | Ruta |
|---|---|
| Vistas | `src/app/templates/bahia/` |
| Páginas | `src/app/web/pages/bahia/` |
| Layout | `src/app/web/layouts/bahia.html` |
| API | `src/api/bahia/` → `/api/v1/bahia` |
| Service | `src/domain/services/bahia_observability.py` |
| Repositorio | `src/domain/repository/bahia_observability.py` |
| Schemas | `src/domain/schemas/bahia_observability.py` |

## Agregación entre almacenes

La observabilidad cruza las bases de identidad y de Workspaces. El
repositorio **no** hace joins entre bases: cada almacén se consulta con su
propia sesión y la unión se hace en memoria por `user_id`, `workspace_id`,
`session_id` y `actor_profile_id`.

## El Actor por sesión

El Actor es contextual al workspace y la sesión selecciona uno. La vista de
usuarios muestra **el Actor seleccionado en esa sesión**: no el último
definido ni el primero del workspace. Una sesión sin Actor seleccionado
aparece sin Actor, y no se inventa uno.

## Explorador de archivos

El alcance es el corpus de un workspace o el corpus global de Knowledge. Las
lecturas pasan por el servicio de Git y su comprobación de rutas: una ruta
absoluta, con `..` o con symlink externo se rechaza antes de tocar el
filesystem. El `RepositoryLocator` es la frontera: sólo las referencias
declaradas resuelven y siempre dentro de la raíz del corpus.

## Permiso

Un único permiso, `bahia.read`, protege las cinco vistas y los ocho
endpoints de la API. El RBAC decide: un rol con el permiso ve la app entera
y un rol sin él recibe 401.

## Cobertura E2E

`src/tests/e2e/bahia.spec.ts` recorre la app en el navegador: el cierre a
visitantes anónimos, el rechazo por RBAC de un rol sin `bahia.read`, las cinco
vistas con sus cifras y sus filtros, el historial de revisiones del corpus y
la carga sin errores de consola. El entorno de la suite es aislado del de
desarrollo: una base unificada propia, corpus Git propio y datos sembrados de forma
determinista. Ver [Pruebas y validación](../testing.md).
