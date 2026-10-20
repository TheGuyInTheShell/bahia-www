/**
 * The two custom views: the node card and the workflow edge.
 *
 * Both exist because the library renders one shape per kind and this editor
 * needs a specific one. Neither adds a dependency: `h` is preact's
 * `createElement`, re-exported by `@logicflow/core` (`lib/index.d.ts:5`).
 */

import { h, PolylineEdge, RectNode } from '@logicflow/core';
import type { BaseNodeModel } from '@logicflow/core';

import { ICON_BOX, iconNodes } from './icons';
import type { IconNode } from './icons';

/** Inside the card, in card units. */
const PAD = 14;
const ICON = 24;
const CHIP = 26;
const GAP = 10;

/**
 * Average advance of the label font, used only to decide where to cut.
 *
 * Measuring real text needs a font engine in the bundle; a card that clips its
 * own name is the failure, and a slightly early cut with the full name in the
 * tooltip is the cheap way to avoid it.
 */
const LABEL_ADVANCE = 7.1;
const SUBTITLE_ADVANCE = 5.6;

function ellipsis(value: string, budget: number): string {
  return value.length > budget ? `${value.slice(0, Math.max(1, budget - 1))}…` : value;
}

/**
 * The node card: body, icon, label and a type hint.
 *
 * `RectNode` draws a rectangle and one centred line of text, which is why the
 * card looks like an anonymous rectangle. Two decisions make it a card:
 *
 * 1. **The icon has to be in the SVG.** `lucide` replaces `<i data-lucide>` in
 *    the HTML panel and cannot render inside a LogicFlow `<svg>`, so the
 *    palette icons reach the canvas by no other route.
 * 2. **`getText()` is suppressed.** The label is drawn here instead, left
 *    aligned beside the icon, with room for a second line. `model.text` still
 *    holds the full label, so nothing else about the node changes — including
 *    the anchor order, which is what makes a named anchor a port.
 *
 * Everything read here is `model.properties` or `model.text`, both populated
 * identically by `lf.addNode()` and `lf.render()`. That is why the icon needs no
 * hydration path of its own.
 */
export class CardNode extends RectNode {
  private get model(): BaseNodeModel {
    return this.props.model;
  }

  /**
   * The glyph's elements, resolved from the name the type declares.
   *
   * `createIcons()` replaces `<i data-lucide>` in the HTML panel and cannot
   * render inside a LogicFlow `<svg>`, so this is the only route a palette
   * icon has to the canvas. The name arrives on the model as `icon`.
   */
  private get icon(): IconNode[] {
    return iconNodes(
      String(this.model.properties.icon ?? ''),
      String(this.model.properties.category ?? 'flow'),
    );
  }

  getShape() {
    const model = this.model;
    const { x, y, width, height } = model;
    const left = x - width / 2;
    const iconX = left + PAD;
    const iconY = y - ICON / 2;
    const textX = iconX + ICON + GAP;
    const available = width - (textX - left) - PAD;
    const label = String(model.text?.value ?? '');
    const type = model.type;

    return h(
      'g',
      null,
      [
        super.getShape(),
        // Native tooltip, and the accessible name for the glyph. One element
        // covers the truncated label and the icon's meaning.
        h('title', null, label),
        // The difference between an entry point and an action has to survive a
        // greyscale screenshot, not just a hue. It was a per-type flag in the
        // icon map; it is `is_trigger`, which every trigger already carries.
        this.model.properties.is_trigger === true
          ? h('rect', {
              className: 'af-node-chip',
              x: iconX - 1,
              y: y - CHIP / 2,
              width: CHIP,
              height: CHIP,
              rx: 7,
            })
          : null,
        ...this.icon.map(([tag, attributes]) =>
          // Authored on ICON_BOX and drawn at ICON: a scale transform is one
          // attribute less to keep in sync than a second copy of every
          // coordinate, and every element needs the same one.
          h(tag, {
            ...attributes,
            className: 'af-node-icon',
            transform: `translate(${iconX} ${iconY}) scale(${ICON / ICON_BOX})`,
            'aria-hidden': 'true',
          }),
        ),
        h(
          'text',
          { className: 'af-node-label', x: textX, y: y - 7 },
          ellipsis(label, Math.floor(available / LABEL_ADVANCE)),
        ),
        h(
          'text',
          { className: 'af-node-sub', x: textX, y: y + 11 },
          ellipsis(type, Math.floor(available / SUBTITLE_ADVANCE)),
        ),
      ],
    );
  }

  /**
   * The label is already drawn above, beside the icon. Returning `null` here is
   * what stops the library from centring a second copy on top of it; the model
   * keeps `text` either way.
   */
  getText(): null {
    return null;
  }
}

/**
 * The workflow edge: `polyline`, plus one class that says where it came from.
 *
 * `BaseEdge.render()` hardcodes `className="lf-edge"` and puts no id on it, so
 * there is no DOM seam to hang an error path off after the fact — the reason
 * the ports are tagged by walking the DOM is that *nodes* expose
 * `getOuterGAttributes()` and edges do not. `getEdge()` is documented as the
 * overridable one, so the class is emitted where the shape is built.
 *
 * Reading `sourceAnchorId` off the model is what keeps this out of the persisted
 * graph: the port name is already there, on both sides of the round trip, and
 * `serializeGraph` never sees a class.
 */
export class WorkflowEdge extends PolylineEdge {
  getEdge() {
    const isError = this.props.model.sourceAnchorId === 'error';
    return h(
      'g',
      { className: isError ? 'af-edge af-edge-error' : 'af-edge' },
      [super.getEdge()],
    );
  }
}
