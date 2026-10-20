/**
 * One node type to one glyph, and the only place that resolves it.
 *
 * The name is declared by the type itself (`icon` in `nodes/*.py`) and served
 * in the palette, so the glyph lives next to the code that draws the node and a
 * type added by another addon arrives with one already working.
 *
 * **No import here, on purpose.** `lucide` is bundled app-wide by
 * `src/app/assets/ts/icons.ts` and published on `window.lucide`; importing the
 * icon set into this bundle would duplicate the ~1700 icons that are already on
 * the page. Reading the global costs nothing and keeps one source of truth.
 *
 * The two exports are the two renderers. The node card is a LogicFlow `<svg>`,
 * which `createIcons()` cannot reach — it replaces `<i data-lucide>` — so the
 * card draws the icon nodes itself. The HTML half keeps using `data-lucide`
 * with the name the same resolution returns.
 */

/** A lucide icon: `[tag, attributes]`, and any number of them per glyph. */
export type IconNode = [string, Record<string, string | number>];

/**
 * The box every icon is authored on. Exported so the node view scales from the
 * same number lucide draws on instead of repeating the 24.
 */
export const ICON_BOX = 24;

/**
 * `data-lucide` spells them in kebab, the icon set exports them in Pascal:
 * `git-branch` is `GitBranch`. This is the only place names are converted.
 */
export function iconExportName(name: string): string {
  return name
    .split('-')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join('');
}

/**
 * Per category, for a type that declares no icon of its own.
 *
 * A node that arrives without a name still gets one, and still gets the same
 * card: a type that renders differently because nobody remembered a name is the
 * bug this file exists to prevent.
 */
const BY_CATEGORY: Record<string, string> = {
  trigger: 'zap',
  code: 'code',
  integration: 'globe',
  data: 'filter',
  control: 'check',
  flow: 'git-branch',
  custom: 'boxes',
};

/** The last resort. Never throws, never renders an empty card. */
const NEUTRAL = 'boxes';

function iconSet(): Record<string, IconNode[]> {
  const lucide = (globalThis as { lucide?: { icons?: Record<string, IconNode[]> } }).lucide;
  return lucide?.icons ?? {};
}

function resolve(declared: string, category: string): string | null {
  const set = iconSet();
  for (const candidate of [declared, BY_CATEGORY[category] ?? '', NEUTRAL]) {
    if (candidate !== '' && set[iconExportName(candidate)] !== undefined) {
      return candidate;
    }
  }
  return null;
}

/**
 * A name `data-lucide` can resolve: the type's own, else its category's, else
 * a neutral one. Falls back to the neutral name when the set is not loaded, so
 * a typo shows up as a missing glyph rather than a thrown render.
 */
export function iconName(declared: string, category: string): string {
  return resolve(declared, category) ?? NEUTRAL;
}

/** The glyph's elements, for a renderer that cannot use `data-lucide`. */
export function iconNodes(declared: string, category: string): IconNode[] {
  const name = resolve(declared, category);
  if (name === null) {
    return [];
  }
  const found = iconSet()[iconExportName(name)];
  return found ?? [];
}
