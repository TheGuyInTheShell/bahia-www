---
type: Frontend
title: Frontend server-rendered
description: UI server-rendered de bah-ia con 13 templates, 4 partials, 16 páginas HTML y assets TypeScript por página.
resource: src/app/
tags: [frontend, jinja, htmx, tailwind, typescript]
status: stable
generated: { by: opencode/deepseek-v4.1-flash-free, at: 2026-11-15T21:15:00Z }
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
| `/bahia/areas` | `BahiaAreasTemplate` | 1 | OK |
| `/bahia/laboratory` | `BahiaLaboratoryTemplate` | 1 | OK |

**Total: 13 templates, 16 rutas.** El addon `automations` añade un template más
bajo `/automations`.

## La app bahía

`bahia` es **una app más** de la aplicación, como `settings` u `options`. No
es un apartado de administración: el acceso lo resuelve el RBAC y un rol con
el permiso `bahia.read` ve la app entera. No hay una vista por rol.

Sus siete vistas son de **solo lectura**: ninguna crea workspaces, no edita
documentos y no toca permisos.

| Vista | Qué muestra |
|---|---|
| `/bahia` | Cifras de la plataforma, workspaces, últimos comandos y sesiones abiertas. |
| `/bahia/workspaces` | Workspaces con su número de miembros y de sesiones abiertas. |
| `/bahia/commands` | Log de los comandos entrantes, filtrable por comando, estado, origen y ventana temporal. |
| `/bahia/users` | Una fila por sesión abierta, con su usuario, su workspace y el Actor seleccionado. |
| `/bahia/files` | Explorador del corpus: listado, vista previa, historial de revisiones y diff. |
| `/bahia/areas` | Áreas de Knowledge y su `index.md`, con alta y edición. |
| `/bahia/laboratory` | Laboratorio de comandos: chats de prueba, ejecución real y traza efímera. |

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
| bahia | `overview`, `workspaces`, `commands`, `users`, `files`, `areas`, `laboratory` |

## Layouts

- `src/app/web/base.html`: shell raíz. Lee `personalization.theme` y
  `personalization.palette_colors`.
- `src/app/web/layouts/`: `home.html`, `panel.html`, `settings.html`,
  `bahia.html`.
- Todos los layouts heredan de `base.html`. `bahia.html` **compone**
  `panel.html`: no redeclara `<html>`, `<head>` ni `<body>` y no tiene un menú
  propio.

## Invariantes de templates

- Cada página hereda de `base.html` a través de un layout compartido y
  sobrescribe solo bloques (`content`, `toolbar`, `scripts`).
- Un layout nunca se convierte en un documento HTML autónomo ni se duplica
  para añadir un asset o una entrada de menú.
- Los cambios de `<head>` se hacen desde Python (`@enqueue_css`,
  `@enqueue_js`, `@CSRF`, `_injectable.head.metas`), nunca con etiquetas
  escritas a mano en el contenido. Los assets compartidos se importan de
  `src/app/context/page_assets.py` (`page_assets`).
- El menú se renderiza con `MenuService.get_menu_component(request, app=...)`;
  las etiquetas viven en `src/app/translates/<locale>/menu.json`. No hay listas
  de navegación hardcodeadas en layouts ni páginas.
- Una vista que necesite otro shell extiende el layout más cercano; no copia el
  documento.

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

## Menú y traducciones

`MenuService.get_menu_component(request, app=...)` construye el HTML del menú
lateral filtrado por los permisos del rol. Cada etiqueta se resuelve con
`translator("menu.<app>.<nodo>", fallback, area="menu")`, de modo que los
catálogos `src/app/translates/<locale>/menu.json` son la única fuente de texto.
El servicio marca con `menu-active` la ruta actual. Los layouts solo insertan
`{{ menu | safe }}`; no conocen rutas ni etiquetas.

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
