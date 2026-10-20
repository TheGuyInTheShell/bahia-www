import { createIcons, icons } from 'lucide';

/**
 * `layouts/panel.html` calls `lucide.createIcons()` on `DOMContentLoaded` and
 * after every HTMX swap, guarded by `if (window.lucide)`. Nothing ever defined
 * that global, so both calls were dead: only the pass below ran, and any markup
 * injected *after* `DOMContentLoaded` — an Alpine `x-for` row, an HTMX fragment
 * swapped in before this module evaluated — kept its `<i data-lucide>`
 * placeholders forever. Publishing the re-scan hook makes the existing calls
 * live and gives late-injected markup a supported way to convert itself.
 *
 * `icons` is on the global too, so a consumer that has to draw a glyph where
 * `data-lucide` cannot reach — inside a LogicFlow `<svg>` — reads the same set
 * the HTML half uses instead of keeping a hand-drawn copy of it.
 */
(window as unknown as { lucide?: unknown }).lucide = {
  createIcons: () => createIcons({ icons }),
  icons,
};

document.addEventListener('DOMContentLoaded', () => {
    createIcons({ icons });
});

document.addEventListener('htmx:load', () => {
    createIcons({ icons });
});
