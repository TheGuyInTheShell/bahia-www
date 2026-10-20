---
type: Frontend
title: Frontend server-rendered
description: UI server-rendered de bah-ia con 7 templates, 6 partials, 23 páginas HTML y assets TypeScript por página.
resource: src/app/
tags: [frontend, jinja, htmx, tailwind, typescript]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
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
| `/dashboard` | `Dashboard` | 1 | OK |
| `/home` | `HomeTemplate` | 1 | OK |
| `/options` | `OptionsTemplate` | 5 | **Parcialmente bloqueado** |
| `/settings` | `SettingsTemplate` | 4 | OK |
| `/sign` | `SignTemplate` | 1 (`/in`) | OK |
| `/sys` | `SysTemplate` | 1 (`/init`) | OK |

**Total: 7 templates, 14 rutas.** El baseline `c4d47a2` tenía 8 ficheros de
template; se perdió el de `binance` y se añadieron `options/` y
`dashboard/` ya presente en el baseline.

Las rutas `/options/fiat/monedas` y `/options/fiat/tasas` dependen del partial
de Fiat, que a su vez importa `src.domain.services.fiat` — **bloqueadas**.

## Partials

Se registran bajo `/partials`. Hay **6** ficheros `partial.py`:

| Prefijo | Controller | Rutas | Estado |
|---|---|---|---|
| `/partials/admin` | `AdminPartial` | 11 | OK |
| `/partials/dashboard` | `StatsPartial` | 1 | OK |
| `/partials/menu` | `MenuPartial` | 1 | OK |
| `/partials/options/fiat` | `FiatPartial` | 8 | **Bloqueado** |
| `/partials/sign` | `SignPartial` | 2 | OK |
| `/partials/sys` | `SysPartials` | 1 | OK |

`AdminPartial` expone el CRUD de roles: listado, detalle, formularios de alta y
edición, modal de borrado, editor de permisos y asignación de usuarios.

`FiatPartial` expone las mutaciones de monedas, tasas directas, tasas custom y
snapshot principal. Todas dependen de `src.domain.services.fiat`.

**Advertencia del runtime:** el directorio `src/app/partials/options/` no tiene
`partial.py` en su raíz, solo el subdirectorio `fiat/`. El auto-router emite
`PartialFileNotFoundWarning` y salta ese directorio, aunque el subdirectorio
`fiat/` sí se registra.

## Páginas HTML

`src/app/web/pages/` contiene **23 páginas HTML**. Las de `banks/`, `finance/`
e `inventory/` existen en disco pero **no tienen controller que las sirva** en
este repositorio: son restos de la versión anterior.

| Grupo | Páginas |
|---|---|
| raíz | `index.html` |
| home | `home/index.html` |
| dashboard | `dashboard/index.html` |
| settings | `index`, `profile`, `personalization`, `roles`, `users` |
| options | `fiat/monedas`, `fiat/tasas` |
| sign / sys | `sign/in`, `sys/init` |
| sin controller | `banks/*` (3), `finance/index`, `inventory/*` (7) |

## Layouts y componentes

- `src/app/web/base.html`: layout raíz; lee `personalization.theme` y
  `personalization.palette_colors`.
- `src/app/web/layouts/`: `home.html`, `panel.html`, `settings.html`.
- `src/app/web/components/dashboard/`: `sales_table.html`, `stats_card.html`,
  `stats_grid.html`.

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
| `pages/options/fiat.ts` | página de Fiat |
| `pages/settings/` | `personalization`, `profile`, `roles`, `users` |
| `pages/sign/in.ts` | inicio de sesión |
| `pages/sys/init.ts` | inicialización del sistema |

El build genera `src/app/web/out/`. `@enqueue_js` y `@enqueue_css` permiten
incluir assets por ruta.

## Internacionalización

`src/app/translates/` contiene tres locales: `en`, `es` y `es-VE`. Solo `en` y
`es` tienen subárbol `scripts/`; `es-VE` no lo tiene.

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

