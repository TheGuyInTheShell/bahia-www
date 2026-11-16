---
name: template-architecture
description: Use when creating or editing any template, layout, page, navigation menu, or head asset under backend/src/app. Prevents standalone HTML shells, hand-written head tags, and hardcoded navigation.
---

# Template architecture

## Core rule

There is exactly one HTML document shell: `backend/src/app/web/base.html`.
Every page reaches it through a shared layout. Layouts add structure with
blocks; pages add only content.

## Never

- Never redeclare `<html>`, `<head>`, or `<body>` outside `base.html`.
- Never turn a layout into an autonomous HTML document. `layouts/bahia.html`
  extends `layouts/panel.html`; it is a composition, not a shell.
- Never hand-write CSS, JS, meta, or CSRF tags inside page content to change
  the head.
- Never hardcode a navigation array in a layout or page.
- Never duplicate a shell to add one head asset or one menu entry.
- Never edit a page by copying its base layout and changing the copy.

## Required pattern

1. Pick the closest existing layout: `layouts/panel.html`,
   `layouts/home.html`, `layouts/settings.html`, or `layouts/bahia.html`.
2. Extend it and override only blocks such as `content`, `toolbar`, or
   `scripts`.
3. Inject head assets from Python with `@enqueue_css`, `@enqueue_js`, or
   `@CSRF`. Use `_injectable.head.metas` through a Python decorator when a
   meta tag is needed. Import the shared `page_assets` decorator from
   `src/app/context/page_assets.py` instead of duplicating its asset list.
4. Render navigation with `MenuService.get_menu_component(request, app=...)`.
   Keep labels in `src/app/translates/<locale>/menu.json`.
5. Add a test that asserts one `<html>`, the shared shell, the translated
   menu, and the Python-injected assets/meta.

## Why

A second shell silently loses the base theme, the global scripts, the
personalization context, and the CSRF meta. It also duplicates navigation and
translations, so the two copies drift. Blocks keep the document unique; Python
keeps the head centralized.
