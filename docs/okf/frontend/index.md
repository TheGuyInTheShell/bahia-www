---
type: Frontend
title: Frontend server-rendered
description: UI server-rendered de bah-ia con 11 templates, 4 partials, 14 páginas HTML y assets TypeScript por página.
resource: src/app/
tags: [frontend, jinja, htmx, tailwind, typescript]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
sources:
  - id: app-tree
    resource: src/app/
    title: Árbol de la UI de bah-ia
    author: human:elies
---

# Frontend server-rendered

La UI combina templates Jinja, partials HTML generados con `fastcore.xml`,
HTMX, Tailwind v4, DaisyUI 5 y assets TypeScript bundeados por página.

## Templates

Los templates se registran por auto-router. El prefijo se deriva de la carpeta
que los contiene.

| Prefijo | Controller | Rutas | Estado |
|---|---|---|---|
| `/` | `Index` | 1 | OK |
| `/dashboard` | `Dashboard` | 1 | Alias que redirige a `/home` |
| `/home` | `HomeTemplate` | 1 | OK |
| `/settings` | `SettingsTemplate` | 4 | OK |
| `/sign` | `SignTemplate` | 1 (`/in`) | OK |
| `/sys` | `SysTemplate` | 1 (`/init`) | OK |
| `/bahia` | `BahiaTemplate` | 1 | OK |
| `/bahia/workspaces` | `BahiaWorkspacesTemplate` | 1 | OK |
| `/bahia/commands` | `BahiaCommandsTemplate` | 1 | OK |
| `/bahia/users` | `BahiaUsersTemplate` | 1 | OK |
| `/bahia/files` | `BahiaFilesTemplate` | 1 | OK |

**Total: 11 templates, 15 rutas.** El addon `automations` añade un template más
bajo `/automations`.

## La app bahía

`bahia` es **una app más** de la aplicación, como `settings` u `options`. No
es un apartado de administración: el acceso lo resuelve el RBAC y un rol con
el permiso `bahia.read` ve la app entera. No hay una vista por rol.

Sus cinco vistas son de **solo lectura**: ninguna crea workspaces, no edita
documentos y no toca permisos.

| Vista | Qué muestra |
|---|---|
| `/bahia` | Cifras de la plataforma, workspaces, últimos comandos y sesiones abiertas. |
| `/bahia/workspaces` | Workspaces con su número de miembros y de sesiones abiertas. |
| `/bahia/commands` | Log de los comandos entrantes, filtrable por comando, estado, origen y ventana temporal. |
| `/bahia/users` | Una fila por sesión abierta, con su usuario, su workspace y el Actor seleccionado. |
| `/bahia/files` | Explorador del corpus: listado, vista previa, historial de revisiones y diff. |

### El Actor en la vista de usuarios

El Actor es **contextual**: el que se muestra es el seleccionado en esa
sesión, no el último definido ni el primero del workspace. Una sesión sin
Actor seleccionado aparece sin Actor, y no se inventa uno.

### El log de comandos

El log describe **qué** se pidió y **cómo** terminó: acción, origen, usuario,
workspace, sesión, idioma, estado y motivos. No guarda el cuerpo del mensaje
ni el razonamiento del modelo.

El origen de la acción es explícito: `explicit` cuando la petición traía un
comando `$[...]` del contrato, `classified` cuando el runtime resolvió la
intención y `pending_classification` cuando la entrada todavía no ha pasado
por el runtime.

### El explorador de archivos

El alcance es el corpus de un workspace o el corpus global de Knowledge. Las
lecturas pasan por el servicio de Git y su comprobación de rutas: una ruta
absoluta, con `..` o con symlink externo se rechaza antes de tocar el
filesystem.

## Partials

Se registran bajo `/partials`. Hay **4** ficheros `partial.py`:

| Prefijo | Controller | Rutas | Estado |
|---|---|---|---|
| `/partials/admin` | `AdminPartial` | 11 | OK |
| `/partials/menu` | `MenuPartial` | 1 | OK |
| `/partials/sign` | `SignPartial` | 2 | OK |
| `/partials/sys` | `SysPartials` | 1 | OK |

`AdminPartial` expone el CRUD de roles: listado, detalle, formularios de alta y
edición, modal de borrado, editor de permisos y asignación de usuarios.

## Páginas HTML

`src/app/web/pages/` contiene las páginas que sirven los templates:

| Grupo | Páginas |
|---|---|
| raíz | `index.html` |
| home | `home/index.html` |
| settings | `index`, `personalization`, `profile`, `roles`, `users` |
| sign / sys | `sign/in`, `sys/init` |
| bahia | `overview`, `workspaces`, `commands`, `users`, `files` |

## Layouts

- `src/app/web/base.html`: shell raíz. Lee `personalization.theme` y
  `personalization.palette_colors`.
- `src/app/web/layouts/`: `home.html`, `panel.html`, `settings.html`,
  `bahia.html`.
- `src/app/web/layouts/bahia.html` es autónomo: no hereda de `base.html` y por
  tanto no depende de la personalización del sistema.

## Assets

`src/app/assets/ts/` contiene el cliente TypeScript:

| Ruta | Contenido |
|---|---|
| `index.ts` | punto de entrada del bundle |
| `lib/api.ts` | cliente HTTP |
| `lib/i18n.ts` | helper de traducciones |
| `lib/session-heartbeat.ts` | heartbeat de sesión |
| `includes/toast.ts` | notificaciones |
| `icons.ts` | iconografía |
| `types/` | `api.ts`, `globals.d.ts`, `modules.d.ts`, `toast.ts` |
| `examples/socket.ts` | ejemplo de socket |
| `pages/settings/` | `personalization`, `profile`, `roles`, `users` |
| `pages/sign/in.ts` | inicio de sesión |
| `pages/sys/init.ts` | inicialización del sistema |

El build genera `src/app/web/out/`. `@enqueue_js` y `@enqueue_css` permiten
incluir assets por ruta.

## Internacionalización

`src/app/translates/` contiene los locales `en` y `es`. Cada locale tiene
`components.json`, `htmx.json`, `layout.json`, `menu.json` y `pages.json`, más
el subárbol `scripts/` con la traducción de cada asset.

## Context processors

El `Jinja2Templates` de `main.py` registra dos context processors:

- `i18n_context_processor` — idioma y traducciones.
- `personalization_context_processor` — expone `personalization` (tema, paleta,
  colores) a partir de `request.state.personalization`.

`base.html` usa `personalization` **sin** `default` en `personalization.theme` y
en `personalization.palette_colors.get(...)`. Por eso cualquier render que no
pase por el middleware de personalización falla con
`jinja2.exceptions.UndefinedError: 'personalization' is undefined`. Ver
[Validación](../validation.md).
