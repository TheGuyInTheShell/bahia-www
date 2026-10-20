/**
 * LogicFlow canvas: mount, node types from registry metadata, and event wiring.
 *
 * The canvas owns positions, connections, selection, ports, viewport and edit
 * state. It never decides whether a flow is publishable: it proposes, the
 * backend answers.
 *
 * One instance per page load. Recreating it on every automation switch loses the
 * viewport and the focus, and the focus loss is invisible.
 *
 * The exact anchor API was read from `node_modules/@logicflow/core/lib` and
 * `es`, not from memory: a named anchor is `{ id, x, y }`, `getDefaultAnchor()`
 * is the overridable seam, and `getAnchorInfo(anchorId)` looks one up by id.
 * That is what makes a port and an anchor the same thing. The arithmetic that
 * turns a port into a coordinate lives in `node-geometry.ts` and is tested
 * there, because `getDefaultAnchor` has to return **absolute** coordinates
 * around a **centre** — see that file for the three lines of library source
 * that prove it.
 *
 * Visuals live in `automations.css`, not here. The canvas only decides *which*
 * class a node carries — category, trigger, run state, invalid — and lets the
 * stylesheet own the palette, so the canvas can never drift from the app theme.
 */

import LogicFlow from '@logicflow/core';
import { BaseNodeModel, PolylineEdgeModel, RectNodeModel } from '@logicflow/core';
import type { Model } from '@logicflow/core';
// The library's stylesheet, plus the panel's own rules. `postcss({ extract })`
// pulls both out of the JS bundle into `web/out/css/automations.css`, which the
// template enqueues explicitly.
import '@logicflow/core/dist/index.css';
import '../../css/automations.css';

import { fromNormalizedGraph, toNormalizedGraph, WORKFLOW_EDGE_TYPE } from './logicflow-adapter';
import { cardSize, portAnchors, renderedSize } from './node-geometry';
import type { AnchorPoint, NodeSize, PortSet } from './node-geometry';
import { CardNode, WorkflowEdge } from './workflow-views';
import type {
  CanvasViewport,
  GraphParseResult,
  NormalizedGraph,
  NodeRunState,
  NodeTypeMetadata,
  TriggerTypeMetadata,
} from '../types';

/** Autosave debounce. A contract, not a magic number in the code. */
export const AUTOSAVE_DEBOUNCE_MS = 800;

export const CANVAS_SELECTOR = '#automations-canvas';

/** The runtime's own guard: the UI must not build a graph it will reject. */
export const MAX_NODES_PER_GRAPH = 100;

/** A zero-height container renders nothing and reports no error. */
export const MIN_CANVAS_HEIGHT = 360;

/** Rounded corners on the orthogonal route. The library rounds, we only ask. */
const EDGE_CORNER_RADIUS = 8;


/** The class hook the stylesheet keys on. Mutating it re-renders the node. */
interface NodeVisuals {
  /** `trigger` for triggers; otherwise the registry category. */
  category: string;
  state?: NodeRunState;
  invalid?: boolean;
  highlighted?: boolean;
}

/** Which workspace mode a fullscreen request actually got. */
export type FullscreenOutcome = 'fullscreen' | 'focus' | 'denied';

export interface CanvasHandlers {
  /**
   * A user edit is pending, before the debounce fires.
   *
   * Without it the badge would jump from "guardado" straight to "guardando" with
   * no "sin guardar" in between, and the user could not tell an edit that had
   * not been persisted yet from one that never will be.
   */
  onEditPending?(): void;
  /** Debounced *user* edit. Hydration never reaches this. */
  onGraphChange(): void;
  onNodeSelected(nodeId: string | null): void;
  /** The stage expanded or collapsed, by either route. */
  onFullscreenChange?(expanded: boolean): void;
  /** The browser refused real fullscreen; the CSS focus mode took over. */
  onFullscreenBlocked?(): void;
  /** The canvas container has no size. The graph is intact; the layout is not. */
  onCanvasResizeFailed?(): void;
}

const DEFAULT_VIEWPORT: CanvasViewport = { x: 0, y: 0, zoom: 1 };

/** One custom node type per registry entry, with an anchor per declared port. */
function portNodeClass(ports: PortSet) {
  return class extends RectNodeModel {
    constructor(
      data: ConstructorParameters<typeof RectNodeModel>[0],
      graphModel: ConstructorParameters<typeof RectNodeModel>[1],
    ) {
      super(data, graphModel);
      // The library only draws anchors for the selected or the hovered node
      // (`BaseNode.getAnchors`). A port you cannot see is not a port, and this
      // editor is built on ports: you cannot tell what you can connect until
      // every node shows what it offers.
      this.setIsShowAnchor(true);
    }

    /**
     * Applies the node's size.
     *
     * `pickNodeConfig` — the list the constructor copies onto the model — does
     * not include `width` or `height`, so a node built by `lf.render()` silently
     * falls back to the library's 100x80 default while the named anchors are
     * placed from `getDefaultAnchor`. Passing the size at the top level is
     * therefore dropped on the hydration path and honoured on the `addNode`
     * path: same graph, two different node sizes. The size travels in
     * `properties` instead, which is exactly where `getData` reads it back from,
     * so both paths agree and the round trip stays stable.
     */
    setAttributes(): void {
      const { width, height } = this.properties as { width?: unknown; height?: unknown };
      if (typeof width === 'number' && width > 0) {
        this.width = width;
      }
      if (typeof height === 'number' && height > 0) {
        this.height = height;
      }
    }

    /**
     * One anchor per declared port, in **absolute model coordinates** around a
     * node **centre**.
     *
     * `portAnchors` owns the arithmetic and its tests assert the numbers; the
     * three facts it rests on are quoted in `node-geometry.ts`. The version
     * that lived here returned `x` and `x + width`, which put the input port on
     * the node's own centre and the output port a full width past its right
     * edge: the edge left into empty canvas, detoured, and arrived at the
     * target's bottom instead of its left side.
     */
    getDefaultAnchor(): AnchorPoint[] {
      return portAnchors(
        this.x,
        this.y,
        // The live dimensions, not the declared ones: a resize has to move the
        // ports with the box, and `setAttributes` has already copied
        // `properties.width`/`height` onto them.
        renderedSize({ width: this.width, height: this.height }, this.size()),
        ports,
      );
    }

    /** The card size for this node's category, so the anchors follow the drawn box. */
    private size(): NodeSize {
      const visuals = this.properties as unknown as Partial<NodeVisuals>;
      return cardSize(visuals.category || 'flow');
    }

    /**
     * Category, trigger and run state reach the DOM as classes.
     *
     * The library spreads everything but `className` onto the outer `<g>`, so
     * `data-node-id` rides along and the stylesheet — not the canvas — owns the
     * look. `lf.register` wraps the view in a mobx observer, so `setProperties`
     * re-renders and these classes survive a drag.
     */
    getOuterGAttributes(): { className: string; 'data-node-id': string } {
      const visuals = this.properties as unknown as Partial<NodeVisuals>;
      const classes = ['af-node', `af-cat-${visuals.category || 'flow'}`];
      // `markRun` writes `null` for a node the run did not reach, which is not a
      // state: `af-state-null` would style it like a real one.
      if (typeof visuals.state === 'string') {
        classes.push(`af-state-${visuals.state}`);
      }
      if (visuals.invalid === true) {
        classes.push('af-invalid');
      }
      if (visuals.highlighted === true) {
        classes.push('af-highlighted');
      }
      return { className: classes.join(' '), 'data-node-id': this.id };
    }

    /** An output anchor only starts edges, an input anchor only ends them. */
    isAllowConnectedAsSource(
      target: BaseNodeModel,
      sourceAnchor?: Model.AnchorConfig,
    ): Model.ConnectRuleResult {
      const source = sourceAnchor?.id ?? '';
      if (ports.inputs.includes(source)) {
        return {
          isAllPass: false,
          msg: 'output_port_required: connect from an output port',
        };
      }
      return super.isAllowConnectedAsSource(target, sourceAnchor);
    }

    isAllowConnectedAsTarget(
      source: BaseNodeModel,
      sourceAnchor?: Model.AnchorConfig,
      targetAnchor?: Model.AnchorConfig,
    ): Model.ConnectRuleResult {
      const target = targetAnchor?.id ?? '';
      if (ports.outputs.includes(target)) {
        return {
          isAllPass: false,
          msg: 'input_port_required: connect into an input port',
        };
      }
      return super.isAllowConnectedAsTarget(source, sourceAnchor, targetAnchor);
    }
  };
}

export class Canvas {
  private readonly lf: LogicFlow;
  private readonly handlers: CanvasHandlers;
  private debounceTimer: number | null = null;
  private registeredTypes = new Set<string>();
  private nodeMeta = new Map<string, NodeTypeMetadata>();
  private triggerMeta = new Map<string, TriggerTypeMetadata>();
  private lastViewport: CanvasViewport = DEFAULT_VIEWPORT;
  /** The element that goes fullscreen: the stage, never the `<svg>`. */
  private readonly stage: HTMLElement;
  /** The browser's own fullscreen is active. */
  private nativeFullscreen = false;
  /** The CSS fallback is standing in for it. */
  private focusMode = false;
  /** Non-null while the container is being observed. Zero size means no canvas. */
  private readonly resizeObserver: ResizeObserver;
  /**
   * True from `render()` until the next frame.
   *
   * `lf.render()` emits `node:add` and `edge:add`, so without this guard every
   * draft hydration would look like a user edit and autosave the graph it had
   * just read — bumping the revision and risking a self-inflicted 409.
   */
  private hydrating = false;

  constructor(container: HTMLElement, handlers: CanvasHandlers) {
    this.handlers = handlers;
    // The stage wraps the canvas, the empty state and the floating controls, so
    // going fullscreen on it keeps the controls reachable. The `<svg>` alone
    // would leave the toolbar behind.
    this.stage = container.closest<HTMLElement>('.af-stage') ?? container;
    this.lf = new LogicFlow({
      container,
      grid: true,
      // The theme paints its own opaque overlay (`.lf-background-area`, an
      // inline `#33353A` in the dark theme). Inline beats a stylesheet, so the
      // honest way to let the app's `--color-base-200` through is to switch the
      // overlay off rather than to reach for `!important`.
      background: false,
      // `themeMode` and `style` are the real keys (`Options.Common`,
      // `lib/options.d.ts:45,73`). `theme: 'dark'` was an index-signature typo:
      // it typechecked, it was discarded, and the library ran on its default
      // theme the whole time.
      //
      // `themeMode` is now deliberately left unset. `automations.css` overrides
      // every value the theme contributes that is actually visible — node body,
      // stroke, icon, label, grid, edges, anchors — and the one value it did not
      // override is the one that hurt: the dark theme's `nodeText.color` is
      // `#EAEAEA`, and the library paints text as `fill="currentColor"` with that
      // colour as a presentation attribute (`es/view/shape/Text.js:33`), so any
      // label the library drew came out near-white on a light card. The default
      // theme's is `#474747` — dark on the light cards, whoever draws it. The
      // rest of the dark theme is already overridden by `automations.css`, and
      // the one value that is not a colour at all (`rect.shadow`) is never
      // rendered: `getNodeStyle()` returns only fill/stroke/stroke-width and
      // `Rect` draws no filter. Q8 in `open-questions.md` recorded this.
      //
      // `polyline` already routes orthogonally; `radius` is what turns the
      // corners soft (`PolylineEdge.getEdge` -> `generateRoundedCorners`).
      style: { polyline: { radius: EDGE_CORNER_RADIUS } },
    });
    // One edge view for every edge, so an error path is a class the stylesheet
    // owns rather than a route the canvas fakes. Registered under the same name
    // the adapter stamps on the wire: `Graph.getComponent` looks the view up by
    // `model.type`, and a model with no view renders nothing at all.
    this.lf.register({
      type: WORKFLOW_EDGE_TYPE,
      view: WorkflowEdge,
      model: PolylineEdgeModel,
    });
    this.wire();
    // `autoResize: true` was the third dead option: the string appears nowhere
    // in the installed package. A `ResizeObserver` is the whole feature.
    this.resizeObserver = new ResizeObserver(() => this.handleResize());
    this.resizeObserver.observe(container);
    document.addEventListener('fullscreenchange', this.handleFullscreenChange);
  }


  /** Registers one canvas type per registry entry. Triggers get no input anchors. */
  registerTypes(nodes: NodeTypeMetadata[], triggers: TriggerTypeMetadata[]): void {
    for (const meta of nodes) {
      this.nodeMeta.set(meta.type, meta);
      const outputs = meta.allow_error_output
        ? [...meta.output_ports, ...(meta.output_ports.includes('error') ? [] : ['error'])]
        : [...meta.output_ports];
      this.register(meta.type, {
        inputs: meta.dynamic_input_ports ? [] : [...meta.input_ports],
        outputs: meta.dynamic_output_ports ? [] : outputs,
      });
    }
    for (const meta of triggers) {
      this.triggerMeta.set(meta.type, meta);
      // Triggers are nodes without input ports; `runtime/graph.py` recognises
      // them by `is_trigger`, not by a separate concept.
      this.register(meta.type, { inputs: [], outputs: ['output'] });
    }
  }

  private register(type: string, ports: PortSet): void {
    if (this.registeredTypes.has(type)) {
      return;
    }
    this.registeredTypes.add(type);
    this.lf.register({ type, view: CardNode, model: portNodeClass(ports) });
  }

  /** True when the type exists in the registry: a manual drop of a fake type is rejected. */
  knows(type: string): boolean {
    return this.nodeMeta.has(type) || this.triggerMeta.has(type);
  }

  isTrigger(type: string): boolean {
    return this.triggerMeta.has(type);
  }

  labelFor(type: string): string {
    return this.nodeMeta.get(type)?.label ?? this.triggerMeta.get(type)?.label ?? type;
  }

  /** The category drives the accent, the grouping in the rail and the badge. */
  categoryFor(type: string): string {
    if (this.triggerMeta.has(type)) {
      return 'trigger';
    }
    return this.nodeMeta.get(type)?.category ?? 'flow';
  }

  /** The glyph the type declares, for `data-lucide` and for the node card. */
  iconFor(type: string): string {
    return (
      this.nodeMeta.get(type)?.icon ?? this.triggerMeta.get(type)?.icon ?? ''
    );
  }

  /**
   * A one-line description for the palette.
   *
   * The node declares its own. Port lists are the fallback for a type that has
   * no description, because the ports are still true and still useful.
   */
  describeFor(type: string): string {
    const described =
      this.nodeMeta.get(type)?.description ?? this.triggerMeta.get(type)?.description ?? '';
    if (described !== '') {
      return described;
    }
    if (this.triggerMeta.has(type)) {
      return 'Punto de entrada del flujo';
    }
    const ports = this.portsFor(type);
    const parts: string[] = [];
    if (ports.inputs.length > 0) {
      parts.push(`entradas: ${ports.inputs.join(', ')}`);
    }
    if (ports.outputs.length > 0) {
      parts.push(`salidas: ${ports.outputs.join(', ')}`);
    }
    return parts.join(' · ');
  }

  portsFor(type: string): { inputs: string[]; outputs: string[] } {
    const meta = this.nodeMeta.get(type);
    if (!meta) {
      return { inputs: [], outputs: ['output'] };
    }
    return {
      inputs: [...meta.input_ports],
      outputs: meta.allow_error_output ? [...meta.output_ports, 'error'] : [...meta.output_ports],
    };
  }

  /**
   * Replaces the graph on the canvas. Never reports a change: this is hydration,
   * and a draft that autosaves itself is indistinguishable from a user edit.
   */
  render(graph: NormalizedGraph, viewport: CanvasViewport = DEFAULT_VIEWPORT): void {
    this.hydrating = true;
    try {
      this.lf.render(
        fromNormalizedGraph(graph, (node) => this.hintFor(node.type, node.is_trigger)),
      );
      this.applyViewport(viewport);
    } finally {
      this.scheduleVisuals();
    }
  }

  addNode(type: string, x: number, y: number): string | null {
    if (!this.knows(type)) {
      return null;
    }
    const size = this.sizeFor(type);
    const model = this.lf.addNode({
      type,
      x,
      y,
      text: this.labelFor(type),
      properties: {
        config: {},
        category: this.categoryFor(type),
        icon: this.iconFor(type),
        is_trigger: this.isTrigger(type),
        version: this.nodeMeta.get(type)?.version ?? this.triggerMeta.get(type)?.version ?? 1,
        x,
        y,
        width: size.width,
        height: size.height,
      },
    });
    // The `node:add` listener schedules the debounce. Scheduling it here as well
    // would save the same graph twice per drop.
    this.scheduleVisuals();
    return model.id;
  }

  /** The visible middle of the viewport, so a keyboard insert lands on screen. */
  center(): { x: number; y: number } {
    const container = this.lf.container;
    const point = this.lf.getPointByClient(
      container.clientWidth / 2,
      container.clientHeight / 2,
    );
    return point.canvasOverlayPosition;
  }

  removeNode(nodeId: string): void {
    this.lf.deleteNode(nodeId);
  }

  /** The graph as the backend must receive it, narrowed and validated. */
  readGraph(): GraphParseResult {
    return toNormalizedGraph(this.lf.getGraphData());
  }

  selectNode(nodeId: string | null): void {
    if (nodeId === null) {
      this.lf.clearSelectElements();
      return;
    }
    this.lf.selectElementById(nodeId);
  }

  /** Edits one node's config without invalidating the rest of the graph. */
  setConfig(nodeId: string, config: Record<string, unknown>): void {
    const model = this.lf.getNodeModelById(nodeId);
    if (model === undefined) {
      return;
    }
    model.setProperty('config', config);
  }

  readConfig(nodeId: string): Record<string, unknown> | null {
    const model = this.lf.getNodeModelById(nodeId);
    if (model === undefined) {
      return null;
    }
    const value: unknown = model.properties.config;
    return typeof value === 'object' && value !== null ? { ...value } : {};
  }

  viewport(): CanvasViewport {
    return this.lastViewport;
  }

  focus(): void {
    this.lf.container.focus();
  }

  zoomIn(): void {
    this.lf.zoom(true);
  }

  zoomOut(): void {
    this.lf.zoom(false);
  }

  fitView(): void {
    this.lf.fitView();
    this.captureViewport();
  }

  /** Zoom 1 at the origin: the state a brand new flow starts in. */
  resetView(): void {
    this.lf.resetTranslate();
    this.lf.zoom(1);
    this.lastViewport = DEFAULT_VIEWPORT;
  }

  /**
   * True while the stage occupies the whole viewport, by either route.
   *
   * Read from the DOM element's own state, never from a flag this class set
   * itself: `Esc` leaves fullscreen without touching the button, and a cached
   * boolean would be wrong for as long as nobody corrected it.
   */
  isFullscreen(): boolean {
    return this.nativeFullscreen || this.focusMode;
  }

  /**
   * Takes the stage to fullscreen, with a CSS fallback for browsers that
   * refuse.
   *
   * The stage, not the `<svg>`: the stage holds the canvas, the empty state and
   * the floating controls, so fullscreen on the SVG alone would hide the only
   * way out. A denied request is not a failure of the canvas — focus mode gives
   * the same workspace inside the page, and the handler tells the user which one
   * they got.
   */
  async enterFullscreen(): Promise<FullscreenOutcome> {
    if (this.isFullscreen()) {
      return 'fullscreen';
    }
    this.focusMode = true;
    this.syncFullscreen();
    const request = this.stage.requestFullscreen?.bind(this.stage);
    if (request === undefined || !document.fullscreenEnabled) {
      this.handlers.onFullscreenBlocked?.();
      return 'focus';
    }
    try {
      await request();
      this.syncFullscreen();
      this.handleResize();
      return 'fullscreen';
    } catch {
      // A missing gesture, an iframe without `allowfullscreen`, a browser
      // policy. The workspace is already in focus mode, so the canvas works.
      this.handlers.onFullscreenBlocked?.();
      return 'denied';
    }
  }

  /** Leaves fullscreen and the CSS fallback together. */
  exitFullscreen(): void {
    this.focusMode = false;
    if (document.fullscreenElement === this.stage) {
      void document.exitFullscreen?.();
    }
    this.syncFullscreen();
  }

  toggleFullscreen(): Promise<FullscreenOutcome> {
    if (this.isFullscreen()) {
      this.exitFullscreen();
      return Promise.resolve('focus');
    }
    return this.enterFullscreen();
  }

  /** One place that decides what the stage looks like, so the two cannot disagree. */
  private syncFullscreen(): void {
    this.nativeFullscreen = document.fullscreenElement === this.stage;
    this.stage.classList.toggle('af-focus-mode', this.isFullscreen());
    this.handlers.onFullscreenChange?.(this.isFullscreen());
  }

  /**
   * The only reliable resize path.
   *
   * `autoResize: true` was the fourth option the installed package ignores, so
   * the SVG kept the size it had at mount and the graph drifted off-stage after
   * a viewport change. `lf.resize()` is the library's own answer, and this
   * observer is the trigger.
   */
  private handleResize(): void {
    const { clientWidth: width, clientHeight: height } = this.lf.container;
    if (width === 0 || height === 0) {
      // A blank white region with no message is the failure this panel exists to
      // rule out. The layout is wrong, not the graph, and the graph is intact.
      this.handlers.onCanvasResizeFailed?.();
      return;
    }
    this.lf.resize(width, height);
    // The viewport is in canvas units, so a resize changes what is visible. It
    // is not refitted: that would move the graph out from under the user, and a
    // pure visual change must not read as an edit.
    this.captureViewport();
  }

  private readonly handleFullscreenChange = (): void => {
    // `Esc` lands here and nowhere else, so this is the only thing that can
    // bring the layout back.
    this.syncFullscreen();
    this.handleResize();
  };

  /**
   * Paints a run onto the canvas: every node's state, the failing ones
   * highlighted, and everything not in the run cleared.
   */
  markRun(states: Map<string, NodeRunState>): void {
    for (const node of this.nodeModels()) {
      const state = states.get(node.id);
      node.setProperties({
        state: state ?? null,
        invalid: false,
        highlighted: state === 'failed' || state === 'completed_with_errors',
      });
    }
    this.scheduleVisuals();
  }

  /**
   * Flags the nodes a validation issue points at.
   *
   * The graph is never discarded over a validation problem: losing the user's
   * work because one port is wrong is the expensive failure.
   */
  markInvalid(nodeIds: Set<string>): void {
    for (const node of this.nodeModels()) {
      node.setProperties({ invalid: nodeIds.has(node.id) });
    }
    this.scheduleVisuals();
  }

  clearNodeStates(): void {
    this.markRun(new Map());
  }

  destroy(): void {
    if (this.debounceTimer !== null) {
      window.clearTimeout(this.debounceTimer);
      this.debounceTimer = null;
    }
    this.resizeObserver.disconnect();
    document.removeEventListener('fullscreenchange', this.handleFullscreenChange);
    this.stage.classList.remove('af-focus-mode');
    this.lf.destroy();
  }

  /** Native drag and drop from the palette; the library has no external drop. */
  onExternalDrop(handler: (type: string, x: number, y: number) => void): void {
    const container = this.lf.container;
    const over = (event: DragEvent) => {
      event.preventDefault();
      if (event.dataTransfer !== null) {
        event.dataTransfer.dropEffect = 'copy';
      }
      // A visible drop target: the canvas has to look armed, not just accept.
      container.classList.add('af-drop-armed');
    };
    const leave = (): void => {
      container.classList.remove('af-drop-armed');
    };
    const drop = (event: DragEvent) => {
      event.preventDefault();
      leave();
      const type = event.dataTransfer?.getData('application/x-automations-node') ?? '';
      if (type === '') {
        return;
      }
      // LogicFlow subtracts the canvas rect inside `getPointByClient`; passing
      // coordinates relative to the rect would apply the offset twice.
      const point = this.lf.getPointByClient(event.clientX, event.clientY);
      handler(type, point.canvasOverlayPosition.x, point.canvasOverlayPosition.y);
    };
    container.addEventListener('dragover', over);
    container.addEventListener('dragleave', leave);
    container.addEventListener('drop', drop);
  }

  private nodeModels(): BaseNodeModel[] {
    const data = this.lf.getGraphData() as { nodes?: { id: string }[] };
    const models: BaseNodeModel[] = [];
    for (const node of data.nodes ?? []) {
      const model = this.lf.getNodeModelById(node.id);
      if (model !== undefined) {
        models.push(model);
      }
    }
    return models;
  }

  private sizeFor(type: string): NodeSize {
    return cardSize(this.categoryFor(type));
  }

  private hintFor(type: string, isTrigger: boolean) {
    const size = this.sizeFor(type);
    return {
      text: this.labelFor(type),
      width: size.width,
      height: size.height,
      category: isTrigger ? 'trigger' : this.categoryFor(type),
      icon: this.iconFor(type),
    };
  }

  /**
   * `lf.translate(t, e)` is a **delta** (`TRANSLATE_X += t`), not a setter, so a
   * plain `translate(viewport.x, viewport.y)` *added* the saved viewport to
   * whatever was already on the canvas. Every hydration drifted further off and
   * the stored viewport grew without bound. `resetTranslate()` first, then the
   * delta, lands exactly on the target.
   *
   * The reset is safe because every write to the transform goes through the
   * clamped `translate`, so the current position is always inside the limits
   * and the negative delta back to 0 is always inside them too.
   */
  private applyViewport(viewport: CanvasViewport): void {
    this.lf.resetTranslate();
    this.lf.translate(viewport.x, viewport.y);
    this.lf.zoom(viewport.zoom === DEFAULT_VIEWPORT.zoom ? 1 : viewport.zoom);
    this.lastViewport = viewport;
  }

  private captureViewport(): void {
    const transform = this.lf.getTransform();
    this.lastViewport = {
      x: transform.TRANSLATE_X,
      y: transform.TRANSLATE_Y,
      zoom: transform.SCALE_X,
    };
  }

  private scheduleAutosave(): void {
    if (this.hydrating) {
      return;
    }
    this.handlers.onEditPending?.();
    if (this.debounceTimer !== null) {
      window.clearTimeout(this.debounceTimer);
    }
    this.debounceTimer = window.setTimeout(() => {
      this.debounceTimer = null;
      this.handlers.onGraphChange();
    }, AUTOSAVE_DEBOUNCE_MS);
  }

  /**
   * Per-port classes, applied straight to the DOM.
   *
   * The library renders every anchor as `<g class="lf-anchor">` with no id, so
   * there is no other seam. Anchors render in `getDefaultAnchor()` order, which
   * makes the nth anchor the nth declared port.
   */
  private scheduleVisuals(): void {
    window.requestAnimationFrame(() => {
      this.hydrating = false;
      for (const element of this.lf.container.querySelectorAll<HTMLElement>('.af-node')) {
        const id = element.getAttribute('data-node-id');
        if (id === null) {
          continue;
        }
        const ports = this.portsFor(this.lf.getNodeModelById(id)?.type ?? '');
        const anchors = element.querySelectorAll<HTMLElement>('.lf-node-content > .lf-anchor');
        anchors.forEach((anchor, index) => {
          const isInput = index < ports.inputs.length;
          const port = isInput ? ports.inputs[index] : ports.outputs[index - ports.inputs.length];
          anchor.classList.add('af-port');
          anchor.classList.toggle('af-port-in', isInput);
          anchor.classList.toggle('af-port-out', !isInput);
          anchor.classList.toggle('af-port-error', port === 'error');
          anchor.classList.toggle('af-port-main', port === 'output' || port === 'input');
        });
      }
    });
  }

  /**
   * The canvas draws no arrow of its own.
   *
   * It used to inject an `#af-arrow` SVG marker and hang it off `.lf-edge-path`
   * with `marker-end`. The library already draws one: `BaseEdge.getArrow()`
   * emits `<marker id="marker-end-{edgeId}">` and `PolylineEdge.getEdge()`
   * hands the polyline the matching `arrowConfig`
   * (`es/view/edge/BaseEdge.js:302-345`). The CSS marker beat that attribute and
   * replaced a correctly-oriented head with one rotated by
   * `orient="auto-start-reverse"` — the arrow in the reference image, reading as
   * pointing the wrong way. The library's own arrow is now left alone, and
   * `automations.css` styles the stroke only. Edge *direction* is fixed at the
   * other end of the line, in `portAnchors`.
   */
  private wire(): void {
    const autosave = (): void => this.scheduleAutosave();
    // The seven events of `editor-canvas.md`. A hover event is deliberately absent.
    this.lf.on('node:add', autosave);
    this.lf.on('node:delete', autosave);
    this.lf.on('node:drop', () => {
      this.scheduleVisuals();
      autosave();
    });
    this.lf.on('edge:add', autosave);
    this.lf.on('edge:delete', autosave);
    this.lf.on('node:properties-change', autosave);
    // Node movement is a graph edit, so it saves. `node:drag` is the honest
    // signal for it: it fires only while a node is actually being dragged, and
    // the debounce turns the whole drag into one save at the end.
    //
    // It is deliberately NOT `graph:transform`. In LogicFlow 2.2.5 `translate`
    // and `zoom` emit that event *unconditionally* — the position guards are
    // inside the bounds check, the emit is not — and dragging a node near the
    // canvas edge pans the canvas from `onDragging`. Wiring the autosave to
    // `graph:transform` made every pan, zoom and drag frame arm a full-draft
    // PUT, and a click on the canvas was enough to start the storm.
    this.lf.on('node:drag', autosave);
    // Panning and zooming are not edits: they only update what `persist()` reads
    // for `editor_state.viewport`, and that rides along with the next real save.
    this.lf.on('graph:transform', () => this.captureViewport());

    this.lf.on('node:click', ({ data }) => {
      this.handlers.onNodeSelected(String(data.id));
    });
    this.lf.on('blank:click', () => {
      this.handlers.onNodeSelected(null);
    });
  }
}
