/**
 * Node geometry: where a card ends and where its ports sit.
 *
 * DOM-free on purpose. `canvas.ts` imports the library and the stylesheet, so
 * `node --experimental-strip-types` cannot load it; this module can, which is
 * what lets `test_canvas_visuals.py` assert the actual coordinates instead of
 * grepping for a formula and hoping.
 *
 * The one fact that has to be right, read from the installed
 * `@logicflow/core@2.2.5` and not from memory:
 *
 * - `BaseNodeModel.transform` is `translate(-x,-y).rotate(r).translate(x,y)`,
 *   which is the identity when `r === 0` (`es/model/node/BaseNodeModel.js:133`).
 * - `getAnchorsByOffset()` returns `getDefaultAnchor()` verbatim when no
 *   `anchorsOffset` is set (`es/model/node/BaseNodeModel.js:543`).
 * - `x` and `y` are the node **centre**: `RectNodeModel.getDefaultAnchor` puts
 *   its four anchors at `x - width/2`, `x + width/2`, `y - height/2`,
 *   `y + height/2` (`es/model/node/RectNodeModel.js`).
 *
 * So a port coordinate is absolute and is offset by *half* the rendered size,
 * never by the whole size. Anchors at `x` and `x + width` leave the node at its
 * own centre and a full width past its right edge, which is how an edge ends up
 * detoured through empty canvas and arriving at a node's bottom.
 */

export interface NodeSize {
  width: number;
  height: number;
}

export interface PortSet {
  inputs: string[];
  outputs: string[];
}

/**
 * The shape a named anchor takes on the wire: a port is an anchor with an id.
 *
 * The index signature is the library's (`Model.AnchorConfig`,
 * `lib/model/BaseModel.d.ts:14-19`): an anchor is an open record, and the model
 * adds to it. Declaring ours without one would not satisfy `getDefaultAnchor`.
 */
export interface AnchorPoint {
  id: string;
  x: number;
  y: number;
  [key: string]: unknown;
}

/**
 * Card size per category. One minimum for everything, one wider card for the
 * labels that need it: `Telegram Send Message` and `HTTP Request` are twice
 * `Finish`, and a card that clips its own name is worse than a slightly larger
 * grid.
 */
const CARD_MIN: NodeSize = { width: 200, height: 72 };
const CARD_WIDE: NodeSize = { width: 232, height: 80 };

/** Categories whose registry label is long enough to need the wide card. */
const WIDE_CATEGORIES = new Set(['code', 'integration']);

export const DEFAULT_NODE_SIZE: NodeSize = CARD_MIN;

export function cardSize(category: string): NodeSize {
  return WIDE_CATEGORIES.has(category) ? CARD_WIDE : CARD_MIN;
}

/**
 * The nth of `total` ports down a side, so the order the registry declares is
 * the order the user reads. Inputs come first because LogicFlow renders anchors
 * in the order `getDefaultAnchor` returns them and `scheduleVisuals` maps the
 * nth anchor to the nth declared port.
 *
 * The `- height / 2` is the whole correction: a fraction of the height measured
 * from the *centre* puts a single port on the bottom border, and the edge that
 * leaves it points out of the card instead of across the gap.
 */
function portY(y: number, height: number, index: number, total: number): number {
  return y - height / 2 + ((index + 1) * height) / (total + 1);
}

/**
 * One anchor per declared port, in absolute model coordinates: inputs on the
 * left edge, outputs on the right edge, `error` wherever the registry puts it.
 */
export function portAnchors(
  x: number,
  y: number,
  size: NodeSize,
  ports: PortSet,
): AnchorPoint[] {
  const { width, height } = size;
  const inputs = ports.inputs.map((id, index) => ({
    id,
    x: x - width / 2,
    y: portY(y, height, index, ports.inputs.length),
  }));
  const outputs = ports.outputs.map((id, index) => ({
    id,
    x: x + width / 2,
    y: portY(y, height, index, ports.outputs.length),
  }));
  return [...inputs, ...outputs];
}

/** Reads the rendered size, so the anchors always follow the drawn box. */
export function renderedSize(
  declared: { width?: unknown; height?: unknown },
  fallback: NodeSize = DEFAULT_NODE_SIZE,
): NodeSize {
  return {
    width: typeof declared.width === 'number' && declared.width > 0 ? declared.width : fallback.width,
    height:
      typeof declared.height === 'number' && declared.height > 0 ? declared.height : fallback.height,
  };
}
