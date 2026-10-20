/**
 * Automations editor state.
 *
 * Loads the palette from the API, normalizes the canvas graph before sending it,
 * and owns the command bar, the rails, the inspector, the versions panel and the
 * execution area. All the logic lives here; the HTML only carries bindings.
 *
 * Alpine is NOT imported: the page loads the app runtime (`index.js`) and the
 * editor registers on that instance. That way the `toastComponent` that
 * `layouts/panel.html` loads stays registered on the same instance, and the addon
 * does not ship a second copy of Alpine.
 *
 * The component is registered as `store` itself, never as `{ ...store }`. Object
 * spread reads an accessor and copies its *value* into a data property, so a
 * spread would freeze `graph` at `null`, `saveState` at `'saved'` and
 * `currentExecution` at `null` — and every getter would degrade silently into a
 * plausible-looking constant instead of failing.
 */

import { Canvas, MAX_NODES_PER_GRAPH } from '../canvas/canvas';
import { iconName } from '../canvas/icons';
import {
  serializeGraph,
  toNormalizedGraph,
  triggerAsNodeMetadata,
  validateGraphPorts,
} from '../canvas/logicflow-adapter';
import type {
  AutomationDraftRead,
  AutomationExecutionRead,
  AutomationSummary,
  AutomationVersionRead,
  CanvasViewport,
  DataRecord,
  DraftRevisionConflict,
  EditorState,
  GraphValidationIssue,
  InspectorTab,
  JsonValue,
  NodeExecutionRead,
  NodeRunState,
  NodeTypeMetadata,
  NormalizedGraph,
  TriggerTypeMetadata,
} from '../types';

const API_ROOT = '/api/v1/automations';
// Single prefix: the partial routes live under `/partials/automations/...`.
// The doubled form 400s, and nothing in the page would explain why.
const CONFIG_PARTIALS = '/partials/automations/nodes';

const COLLAPSED_GROUPS_KEY = 'automations.palette.collapsed';

/** Server contract, not a client preference: FR-031. */
const EXECUTION_PAGE_SIZE = 50;
const TRACE_PAGE_SIZE = 200;

/** `completed_with_errors` means a handled error branch, not a failure. */
const STATUS_TONE: Record<string, string> = {
  queued: 'badge-ghost',
  running: 'badge-info',
  retrying: 'badge-warning',
  waiting: 'badge-ghost',
  completed: 'badge-success',
  completed_with_errors: 'badge-warning',
  failed: 'badge-error',
  cancelled: 'badge-ghost',
};

const STATUS_LABEL: Record<string, string> = {
  queued: 'en cola',
  running: 'en ejecución',
  waiting: 'esperando',
  retrying: 'reintentando',
  completed: 'completada',
  completed_with_errors: 'completada con errores',
  failed: 'fallida',
  cancelled: 'cancelada',
};

const SAVE_LABEL = {
  loading: 'Cargando',
  idle: 'Sin guardar',
  saving: 'Guardando',
  saved: 'Guardado',
  error: 'Error al guardar',
  conflict: 'Conflicto',
} as const;

const INSPECTOR_LABEL: Record<InspectorTab, string> = {
  config: 'Configurar',
  input: 'Entrada',
  output: 'Salida',
  errors: 'Errores',
  debug: 'Depuración',
};

const INSPECTOR_TABS: InspectorTab[] = ['config', 'input', 'output', 'errors', 'debug'];

const EMPTY_DRAFT: AutomationDraftRead = {
  definition: { schema_version: 1, nodes: [], edges: [] },
  editor_state: {},
  revision: 0,
};

class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (response.status === 204) {
    return undefined as T;
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (body as { detail?: { code?: string; message?: string } } | null)?.detail;
    throw new ApiError(
      response.status,
      detail?.code ?? `request_failed_${response.status}`,
      detail?.message ?? 'request_failed',
    );
  }
  return body as T;
}

/** A draft that was never saved is not a failure; it is a new automation. */
function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

function readCollapsedGroups(): Record<string, boolean> {
  try {
    const raw = window.localStorage.getItem(COLLAPSED_GROUPS_KEY);
    const parsed: unknown = raw === null ? {} : JSON.parse(raw);
    return typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)
      ? (parsed as Record<string, boolean>)
      : {};
  } catch {
    // A corrupt or unavailable store is not worth failing a page load over.
    return {};
  }
}

const store = {
  // --- data ---------------------------------------------------------------
  automations: [] as AutomationSummary[],
  palette: [] as NodeTypeMetadata[],
  triggers: [] as TriggerTypeMetadata[],
  paletteGroups: [] as { category: string; items: NodeTypeMetadata[] }[],
  selectedUid: null as string | null,
  selected: null as AutomationSummary | null,
  draft: null as AutomationDraftRead | null,
  editor: { type: 'loading' } as EditorState,
  issues: [] as GraphValidationIssue[],
  conflict: null as DraftRevisionConflict | null,
  revision: 0,
  versions: [] as AutomationVersionRead[],
  executions: [] as AutomationExecutionRead[],
  traces: [] as NodeExecutionRead[],
  viewport: { x: 0, y: 0, zoom: 1 } as CanvasViewport,

  // --- canvas -------------------------------------------------------------
  canvas: null as Canvas | null,
  selectedNodeId: null as string | null,
  /**
   * The stage owns the whole viewport, by native fullscreen or its CSS
   * fallback. Page state owns it and the canvas reports it, so `Esc` — which
   * never touches a button — still updates the control.
   */
  canvasExpanded: false,
  canvasFullscreenBlocked: false,
  configSchema: null as Record<string, unknown> | null,
  configValues: {} as Record<string, JsonValue>,
  configFieldErrors: {} as Record<string, string>,
  configFieldsHtml: '',
  configFieldsError: '',
  /**
   * The node's configuration partial is in flight.
   *
   * Its own flag because until it lands, `configFieldsHtml` and
   * `configFieldsError` are both empty — and the Config tab's answer to that is
   * "Este tipo de nodo no declara esquema de configuración", which is a lie for
   * every node that has a form. The same loading/empty confusion the rail had.
   */
  configLoading: false,
  /**
   * An execution's per-node trace is in flight.
   *
   * This one gates four panels, not one: Input, Output, Errors and Debug all
   * read `traces`, so they wait on the same fetch and are honest or wrong
   * together. Errors is the worst case — `lastErrorMessage()` reads whatever run
   * is loaded, so clicking a new execution row used to show the *previous* run's
   * error as if it were the current one.
   */
  tracesLoading: false,
  /**
   * The execution whose trace is being fetched.
   *
   * The id to compare a response against, exactly as `selectedNodeId` is for
   * the configuration form: two execution rows clicked faster than the network
   * answers must not leave the first run's trace painted under the second row's
   * name.
   */
  tracesRequest: null as string | null,
  /**
   * Working copies for the editors that cannot bind straight to the value.
   *
   * A key-value grid needs a list of pairs because `x-model` cannot write to
   * `obj[key]`, and a JSON box needs a string because the value it holds is an
   * object. Both write back into `configValues` when the user is done, so what
   * gets persisted is the real value and not the editing buffer. The names are
   * the ones the server-rendered form binds to.
   */
  pairs: {} as Record<string, [string, string][]>,
  rawJson: {} as Record<string, string>,
  expressionSources: {} as Record<string, string>,
  expressionEnabled: {} as Record<string, boolean>,
  expressionFallbacks: {} as Record<string, JsonValue>,
  notice: '',
  announcement: '',
  busy: false,
  /**
   * The panel is waiting for its first payload.
   *
   * Its own flag because `automations`, `palette` and `triggers` all start as
   * empty arrays, and "empty" is the copy the rail and the palette reserve for
   * *there is nothing here*. Rendering that while three requests are in flight
   * makes loading and failing look identical, which is the one thing this panel
   * exists not to do (`index.html`, and `spec.md` FR-011's sibling rule).
   *
   * Cleared when the requests settle **either way**: the failure path already
   * states itself through `notice`, so a failed boot and a slow boot never share
   * a frame.
   */
  booting: true,
  /** The execution log's first page, which has an empty state of its own. */
  executionsLoading: false,
  // One save in flight, one queued behind it. See `persist()`.
  saveInFlight: false,
  saveQueued: false,
  executionCursor: null as number | null,
  filters: { mode: '', status: '', error_type: '' } as Record<string, string>,

  // --- workspace ----------------------------------------------------------
  // Below `lg` the inspector is an overlay, and an overlay the user did not ask
  // for is an ambush: it would cover the right third of the screen from load
  // and swallow the controls underneath it.
  inspector: {
    open: typeof window !== 'undefined' && window.matchMedia('(min-width: 1024px)').matches,
    pinned: false,
    tab: 'config',
  } as {
    open: boolean;
    pinned: boolean;
    tab: InspectorTab;
  },
  inspectorTabs: INSPECTOR_TABS,
  versionsOpen: false,
  versionPreview: null as number | null,
  rollbackPending: null as number | null,
  rollbackBusy: false,
  livePending: false,
  paletteQuery: '',
  collapsedGroups: readCollapsedGroups(),
  railOpen: { palette: false, inspector: false },
  editingName: false,
  nameDraft: '',

  // --- derived ------------------------------------------------------------
  get graph(): NormalizedGraph | null {
    if (
      this.editor.type === 'ready' ||
      this.editor.type === 'dirty' ||
      this.editor.type === 'saving'
    ) {
      return this.editor.graph;
    }
    return null;
  },

  get saveState(): keyof typeof SAVE_LABEL {
    if (this.conflict !== null) {
      return 'conflict';
    }
    switch (this.editor.type) {
      case 'loading':
        return 'loading';
      case 'saving':
        return 'saving';
      case 'dirty':
        return 'idle';
      case 'error':
        return 'error';
      default:
        return 'saved';
    }
  },

  get saveLabel(): string {
    return SAVE_LABEL[this.saveState];
  },

  get saveTone(): string {
    switch (this.saveState) {
      case 'saving':
        return 'badge-info';
      case 'idle':
        return 'badge-warning';
      case 'error':
        return 'badge-error';
      case 'conflict':
        return 'badge-error';
      case 'loading':
        return 'badge-ghost';
      default:
        return 'badge-success';
    }
  },

  get currentExecution(): AutomationExecutionRead | null {
    return this.executions[0] ?? null;
  },

  get graphIsEmpty(): boolean {
    return (this.graph?.nodes.length ?? 0) === 0;
  },

  /** The revision the live runtime would execute, if there is one. */
  get publishedRevision(): number | null {
    return this.versions.find((item) => item.state === 'published')?.revision ?? null;
  },

  get selectedNode() {
    const node = this.graph?.nodes.find((item) => item.id === this.selectedNodeId);
    if (node === undefined) {
      return null;
    }
    return {
      id: node.id,
      type: node.type,
      label: this.canvas?.labelFor(node.type) ?? node.type,
      category: this.canvas?.categoryFor(node.type) ?? 'flow',
      description: this.canvas?.describeFor(node.type) ?? '',
      ports: this.canvas?.portsFor(node.type) ?? { inputs: [], outputs: [] },
      isTrigger: node.is_trigger,
      status: this.nodeStatus(node.id),
    };
  },

  get filteredTriggers(): TriggerTypeMetadata[] {
    return this.triggers.filter((item) =>
      matches(item.label, item.type, 'Disparadores', this.paletteQuery),
    );
  },

  get filteredGroups(): { category: string; items: NodeTypeMetadata[] }[] {
    return this.paletteGroups
      .map((group) => ({
        category: group.category,
        items: group.items.filter((item) =>
          matches(item.label, item.type, group.category, this.paletteQuery),
        ),
      }))
      .filter((group) => group.items.length > 0);
  },

  get paletteIsEmpty(): boolean {
    return this.filteredTriggers.length === 0 && this.filteredGroups.length === 0;
  },

  statusTone(status: string): string {
    return STATUS_TONE[status] ?? 'badge-ghost';
  },

  /**
   * The icon a palette item shows.
   *
   * The name comes from the type's own metadata and is resolved in
   * `canvas/icons.ts`, the same module the node card reads: two renderers, one
   * resolution, and a type nobody mapped still draws something.
   */
  iconName(declared: string, category: string): string {
    return iconName(declared, category);
  },

  inspectorLabel(tab: InspectorTab): string {
    return INSPECTOR_LABEL[tab];
  },

  /** `started_at`/`finished_at` are nullable, so an unfinished node has none. */
  traceDuration(trace: NodeExecutionRead | null): string {
    if (trace === null) {
      return '—';
    }
    const start = trace.started_at === null ? null : Date.parse(trace.started_at);
    const end = trace.finished_at === null ? null : Date.parse(trace.finished_at);
    if (start === null || end === null || Number.isNaN(start) || Number.isNaN(end)) {
      return '—';
    }
    return `${Math.max(0, end - start)} ms`;
  },

  statusLabel(status: string): string {
    return STATUS_LABEL[status] ?? status;
  },

  nodeLabel(nodeId: string): string {
    const node = this.graph?.nodes.find((item) => item.id === nodeId);
    if (node === undefined) {
      return nodeId;
    }
    return this.canvas?.labelFor(node.type) ?? node.type;
  },

  nodeStatus(nodeId: string): NodeRunState | null {
    const status = this.nodeTrace(nodeId)?.status;
    return status === undefined ? null : (status as NodeRunState);
  },

  /** Incoming edges of a node, following the port the data arrives on. */
  incomingFor(nodeId: string): { source: string; port: string }[] {
    return (this.graph?.edges ?? [])
      .filter((edge) => edge.target === nodeId)
      .map((edge) => ({ source: edge.source, port: edge.target_port }));
  },

  outgoingFor(nodeId: string): { target: string; port: string }[] {
    return (this.graph?.edges ?? [])
      .filter((edge) => edge.source === nodeId)
      .map((edge) => ({ target: edge.target, port: edge.source_port }));
  },

  hasIncoming(nodeId: string): boolean {
    return this.incomingFor(nodeId).length > 0;
  },

  // --- lifecycle ----------------------------------------------------------
  async load(): Promise<void> {
    // Without this, a failed API call leaves an unhandled rejection and a panel
    // that merely looks empty — the exact "did it fail or is it just blank?"
    // this bundle exists to close.
    this.booting = true;
    try {
      const [automations, palette, triggers] = await Promise.all([
        requestJson<AutomationSummary[]>(`${API_ROOT}/`),
        requestJson<NodeTypeMetadata[]>(`${API_ROOT}/node-types`),
        requestJson<TriggerTypeMetadata[]>(`${API_ROOT}/trigger-types`),
      ]);
      this.automations = automations;
      this.palette = palette;
      this.triggers = triggers;
      this.paletteGroups = groupByCategory(palette);
    } catch (error) {      this.notice =
        error instanceof ApiError && error.status === 401
          ? 'Tu sesión expiró. Inicia sesión de nuevo para cargar las automatizaciones.'
          : 'La API de automatizaciones no respondió. El editor no está disponible.';
      this.fail(error);
      return;
    } finally {
      // Not in the `try`: a boot that failed has to leave the skeletons too, or
      // the panel shows placeholders forever over a stated error.
      this.booting = false;
    }
    this.mountCanvas();
    // The palette and the flow list are `x-for` templates: Alpine injects them
    // after `DOMContentLoaded`, which is when `panel.html` converts icons. One
    // more pass, after the scheduler has flushed, is what makes the icons in
    // those rows exist at all.
    await new Promise((resolve) => window.requestAnimationFrame(() => resolve(null)));
    this.refreshIcons();
  },

  /** One instance per page load, destroyed if Alpine tears the tree down. */
  mountCanvas(): void {
    const container = document.querySelector<HTMLElement>('#automations-canvas');
    if (container === null) {
      this.notice = 'El lienzo no está en la página.';
      return;
    }
    if (this.canvas !== null) {
      return;
    }
    this.canvas = new Canvas(container, {
      onEditPending: () => {
        // The honest "there is an edit the server has not seen" window.
        const parsed = this.canvas?.readGraph();
        if (parsed?.ok === true) {
          this.editor = { type: 'dirty', graph: parsed.graph };
        }
      },
      onGraphChange: () => {
        void this.persist();
      },
      onNodeSelected: (nodeId) => {
        this.selectNode(nodeId);
      },
      onFullscreenChange: (expanded) => {
        this.canvasExpanded = expanded;
        if (expanded) {
          this.canvasFullscreenBlocked = false;
        }
      },
      onFullscreenBlocked: () => {
        // The workspace still expanded, in CSS. Saying so beats a button that
        // looks like it did nothing.
        this.canvasFullscreenBlocked = true;
        this.announce('El navegador noallows pantalla completa; modo foco activo');
      },
      onCanvasResizeFailed: () => {
        // A canvas with no size renders nothing and reports nothing. The graph
        // is untouched, so this is stated, not repaired.
        this.notice = 'El lienzo no tiene tamaño visible. Recarga la página para recuperarlo.';
        this.announce('El lienzo no tiene tamaño visible');
      },
    });
    this.canvas.registerTypes(this.palette, this.triggers);
    this.canvas.onExternalDrop((type, x, y) => {
      this.insertNode(type, x, y);
    });
  },

  destroy(): void {
    this.canvas?.destroy();
    this.canvas = null;
    this.canvasExpanded = false;
  },

  /**
   * Enters or leaves the expanded workspace.
   *
   * A state change, never an edit: entering fullscreen moves nothing, so it
   * must not arm the debounced draft save. The canvas reports back through
   * `onFullscreenChange`, which is also how `Esc` lands.
   */
  async toggleCanvasFullscreen(): Promise<void> {
    if (this.canvas === null) {
      return;
    }
    await this.canvas.toggleFullscreen();
  },

  // --- palette ------------------------------------------------------------
  /** Keyboard path: insert at the visible centre, not at a stale drag point. */
  insertNode(type: string, x?: number, y?: number): void {
    if (this.canvas === null || this.selectedUid === null) {
      return;
    }
    if (!this.canvas.knows(type)) {
      this.issues = [
        { path: 'palette', code: 'node_unknown', message: `tipo de nodo desconocido: ${type}` },
      ];
      return;
    }
    const at = x === undefined || y === undefined ? this.canvas.center() : { x, y };
    const nodeId = this.canvas.addNode(type, at.x, at.y);
    if (nodeId === null) {
      return;
    }
    this.canvas.selectNode(nodeId);
    // `addNode` already scheduled the debounced save. Saving here as well would
    // PUT the same graph twice per drop.
    this.selectNode(nodeId);
    this.announce(`${this.canvas.labelFor(type)} añadido`);
  },

  removeNode(nodeId: string): void {
    if (this.canvas === null) {
      return;
    }
    // Before the delete, not after: `GraphModel.deleteNode` opens with
    // `this.nodesMap[nodeId].model` (`es/model/GraphModel.js:758`), which throws
    // on an id it does not know. LogicFlow's own Backspace shortcut clears the
    // selection first for the same reason, and `lf.deleteNode` does not.
    this.canvas.selectNode(null);
    this.canvas.removeNode(nodeId);
    if (this.selectedNodeId === nodeId) {
      this.selectedNodeId = null;
    }
    if (this.canvas.readGraph().ok) {
      void this.persist();
    }
  },

  /**
   * The canvas keyboard, in one place.
   *
   * Alpine cannot express "Delete or Backspace" as one attribute.
   * `isListeningForASpecificKeyThatHasntBeenPressed` short-circuits only on a
   * **single** key modifier (`alpinejs/dist/module.cjs.js:3471`), so
   * `@keydown.delete.backspace` skips the handler for *every* key: with two,
   * neither is a system modifier, the block is skipped and the function
   * returns true. Two attributes would work and duplicate the expression, so
   * the keys are read from the event instead.
   *
   * `accessibility.md` promises `Delete` *o* `Backspace` and only `Delete` was
   * ever bound. What is not promised here is Tab reaching a node: the library
   * renders node `<g>`s with `onFocus` but no `tabindex`, so nothing inside the
   * canvas is focusable but the container itself. Deleting therefore acts on the
   * selected node, which only a mouse click or a palette insert can set.
   */
  keyCanvas(event: KeyboardEvent): void {
    const target = event.target as HTMLElement | null;
    // `role="application"` routes every key here, and a text field may live
    // inside the canvas one day. Backspace in a field is not a delete.
    if (target?.closest('input, textarea, select, [contenteditable="true"]') !== null) {
      return;
    }
    // A modified Backspace is a different gesture: browsers and editors give it
    // their own meaning, and swallowing it would be surprising.
    if (event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }
    if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault();
      // The guard is also what stops a held key from deleting the whole flow:
      // the first press nulls `selectedNodeId`, so the repeats short-circuit.
      if (this.selectedNodeId !== null) {
        this.removeNode(this.selectedNodeId);
      }
      return;
    }
    if (event.key === 'Escape') {
      this.clearSelection();
    }
  }
,

  /**
   * Folds a category. `collapsedGroups[category] === true` means folded, so the
   * stored flag is the negation of "is it open" — writing `!groupOpen` would
   * store `false` for a category that was just folded, and the fold would never
   * take effect.
   */
  toggleGroup(category: string): void {
    const collapsed = this.collapsedGroups[category] !== true;
    this.collapsedGroups = { ...this.collapsedGroups, [category]: collapsed };
    try {
      window.localStorage.setItem(COLLAPSED_GROUPS_KEY, JSON.stringify(this.collapsedGroups));
    } catch {
      // Remembering the fold is a convenience, not a requirement.
    }
  },

  groupOpen(category: string): boolean {
    return this.collapsedGroups[category] !== true;
  },

  /** `/` focuses the palette search, unless the user is already typing. */
  focusPaletteSearch(event: KeyboardEvent): void {
    if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) {
      return;
    }
    const target = event.target as HTMLElement | null;
    if (target?.closest('input, textarea, select, [contenteditable="true"]') !== null) {
      return;
    }
    event.preventDefault();
    this.railOpen.palette = true;
    const field = document.querySelector<HTMLInputElement>('#palette-search');
    field?.focus();
  },

  // --- selection and inspector -------------------------------------------
  /**
   * Selects a node and loads its schema-rendered fields.
   *
   * Selection never opens a blocking modal: it fills the inspector, which is what
   * makes switching between nodes while editing possible at all.
   */
  async selectNode(nodeId: string | null): Promise<void> {
    if (this.selectedNodeId === nodeId) {
      return;
    }
    this.selectedNodeId = nodeId;
    if (nodeId === null) {
      this.resetConfig();
      return;
    }
    this.inspector.open = true;
    this.inspector.tab = 'config';
    const node = this.graph?.nodes.find((item) => item.id === nodeId);
    if (node === undefined) {
      return;
    }
    // Triggers live in the canvas too and they have a form like any node, so
    // both palettes are consulted: reading only `this.palette` is what made
    // every trigger's form 404.
    this.configSchema =
      this.palette.find((item) => item.type === node.type)?.configuration_schema ??
      this.triggers.find((item) => item.type === node.type)?.configuration_schema ??
      null;
    this.configValues = { ...node.config };
    this.configFieldErrors = {};
    this.configFieldsHtml = '';
    this.configFieldsError = '';
    this.pairs = {};
    this.rawJson = {};
    this.hydrateExpressionState(node.config);
    this.configLoading = true;
    try {
      const html = await this.fetchConfigForm(node.type, nodeId);
      if (html !== null && this.selectedNodeId === nodeId) {
        this.configFieldsHtml = html;
      }
    } finally {
      // Guarded, and that is the whole point: selecting B while A is in flight
      // would otherwise let A's `finally` clear the flag while B's form is still
      // on the way, and the spinner would stop over an empty panel.
      if (this.selectedNodeId === nodeId) {
        this.configLoading = false;
      }
    }
  },

  clearSelection(): void {
    void this.selectNode(null);
    this.canvas?.focus();
  },

  setInspectorTab(tab: InspectorTab): void {
    this.inspector.tab = tab;
  },

  /** Arrow-key navigation over the tablist, per `accessibility.md`. */
  moveInspectorTab(step: number): void {
    const index = INSPECTOR_TABS.indexOf(this.inspector.tab);
    const next = INSPECTOR_TABS[(index + step + INSPECTOR_TABS.length) % INSPECTOR_TABS.length];
    if (next !== undefined) {
      this.inspector.tab = next;
    }
  },

  applyConfig(): void {
    if (this.canvas === null || this.selectedNodeId === null) {
      return;
    }
    this.collectConfigBuffers();
    this.collectExpressionValues();
    const errors = validateAgainstSchema(this.configSchema, this.configValues);
    this.configFieldErrors = errors;
    if (Object.keys(errors).length > 0) {
      this.announce('Corrige los campos marcados antes de aplicar');
      return;
    }
    this.canvas.setConfig(this.selectedNodeId, this.configValues);
    this.announce('Configuración aplicada');
  },

  /**
   * Folds the editing buffers back into `configValues` before saving.
   *
   * A key-value grid and a JSON box cannot write to the value they edit, so
   * they keep a buffer. Applying is the one moment both are known to be
   * consistent with what is on screen, which is why it happens here and not on
   * every keystroke.
   *
   * A cleared number is the third thing that is not the value. `<input
   * type="number">` hands back `''` when the user empties it, and `''` is not a
   * number: the backend rejects it, so saving a flow whose optional `rearm_pct`
   * had been cleared fails on a field the user believes he left alone. Dropping
   * the key says what emptying meant — "use the default" — and it is a required
   * field that now reports missing instead, which is the truth.
   */
  collectConfigBuffers(): void {
    for (const [field, pairs] of Object.entries(this.pairs)) {
      const next: Record<string, string> = {};
      for (const [key, value] of pairs) {
        if (key !== '') {
          next[key] = value;
        }
      }
      this.configValues[field] = next;
    }
    for (const [field, raw] of Object.entries(this.rawJson)) {
      if (raw.trim() !== '') {
        const parsed = tryParseJson(raw);
        if (parsed !== undefined) {
          this.configValues[field] = parsed;
        }
      }
    }
    for (const [field, value] of Object.entries(this.configValues)) {
      if (value === '' && this.isNumericField(field)) {
        delete this.configValues[field];
      }
    }
  },

  /** Load explicit expression wrappers without treating them as literals. */
  hydrateExpressionState(config: Record<string, JsonValue>): void {
    this.expressionSources = {};
    this.expressionEnabled = {};
    this.expressionFallbacks = {};
    for (const [field, value] of Object.entries(config)) {
      if (isExpressionValue(value)) {
        this.expressionSources[field] = value.$expression;
        this.expressionEnabled[field] = true;
      }
    }
  },

  isExpressionField(field: string): boolean {
    return this.expressionEnabled[field] === true;
  },

  toggleExpression(field: string): void {
    if (this.isExpressionField(field)) {
      this.expressionEnabled[field] = false;
      const fallback = this.expressionFallbacks[field];
      this.configValues[field] = fallback ?? null;
      this.announce(`Campo ${field} volvió a valor literal`);
      return;
    }
    const current = this.configValues[field];
    if (!isExpressionValue(current)) {
      this.expressionFallbacks[field] = current ?? null;
    }
    this.expressionEnabled[field] = true;
    this.expressionSources[field] ??= `{{ $data.${field} }}`;
    this.announce(`Campo ${field} usa una expresión`);
  },

  insertExpression(field: string, path: string): void {
    this.expressionEnabled[field] = true;
    this.expressionSources[field] = `{{ $data.${path} }}`;
    this.announce(`Campo ${path} insertado en ${field}`);
  },

  collectExpressionValues(): void {
    for (const [field, enabled] of Object.entries(this.expressionEnabled)) {
      if (!enabled) {
        continue;
      }
      const source = this.expressionSources[field]?.trim();
      if (source === undefined || source === '') {
        continue;
      }
      this.configValues[field] = { $expression: source };
    }
  },

  /** Paths observed in the most recent upstream execution trace. */
  expressionPaths(): string[] {
    const paths = new Set<string>();
    if (this.selectedNodeId === null) {
      return [];
    }
    for (const edge of this.incomingFor(this.selectedNodeId)) {
      const trace = this.nodeTrace(edge.source);
      const data = trace?.output_json.data;
      if (!Array.isArray(data)) {
        continue;
      }
      for (const item of data.slice(0, 5)) {
        if (isRecord(item)) {
          collectExpressionPaths(item, '', paths, 0);
        }
      }
    }
    return [...paths].sort();
  },

  /**
   * Whether the schema declares `field` as a number or an integer.
   *
   * The schema is the authority — the same one the form was rendered from — so
   * a field that is a string is never dropped however empty it looks.
   */
  isNumericField(field: string): boolean {
    const properties = this.configSchema?.properties;
    if (properties === undefined || properties === null) {
      return false;
    }
    const type = (properties as Record<string, { type?: string }>)[field]?.type;
    return type === 'number' || type === 'integer';
  },

  /**
   * The pairs a key-value field is showing, in `Object.entries` order.
   *
   * Built on read rather than kept in sync: a buffer that drifts from the
   * value is the bug this avoids, and the rebuild is a handful of entries.
   */
  pairsFor(field: string): [string, string][] {
    const cached = this.pairs[field];
    if (cached !== undefined) {
      return cached;
    }
    const value = this.configValues[field];
    const entries: [string, string][] =
      value !== null && typeof value === 'object' && !Array.isArray(value)
        ? Object.entries(value as Record<string, unknown>).map(([key, item]) => [
            key,
            String(item ?? ''),
          ])
        : [];
    this.pairs[field] = entries;
    return entries;
  },

  addPair(field: string): void {
    this.pairs[field] = [...this.pairsFor(field), ['', '']];
  },

  /**
   * Drops the row at `index`, not the row with that key.
   *
   * Two rows can legitimately share a key while the user renames one of them,
   * and dropping by key would delete both — taking the value the user was
   * about to re-key along with it.
   */
  dropPair(field: string, index: number): void {
    this.pairs[field] = this.pairsFor(field).filter((_, at) => at !== index);
  },

  /** `x-init` on a JSON field: shows the current value, indented. */
  stringify(value: JsonValue | undefined): string {
    return value === undefined || value === null ? '' : JSON.stringify(value, null, 2);
  },

  /**
   * A JSON field that does not parse becomes a field error instead of a
   * silently dropped value: `applyConfig` reports it and the save stops.
   */
  parseJson(field: string): void {
    const raw = this.rawJson[field] ?? '';
    const parsed = raw.trim() === '' ? null : tryParseJson(raw);
    const errors = { ...this.configFieldErrors };
    if (parsed === undefined) {
      errors[field] = 'JSON inválido';
    } else {
      delete errors[field];
      this.configValues[field] = parsed;
    }
    this.configFieldErrors = errors;
  },

  async fetchConfigForm(nodeType: string, nodeId: string): Promise<string | null> {
    try {
      const response = await fetch(configPartialUrl(nodeType), {
        credentials: 'same-origin',
        headers: { 'HX-Request': 'true' },
      });
      if (!response.ok) {
        throw new ApiError(response.status, 'config_partial_failed', 'request_failed');
      }
      const html = await response.text();
      // Clicking through nodes faster than the network answers must not leave
      // node A's fields on screen while node B's header is shown.
      if (this.selectedNodeId !== nodeId) {
        return null;
      }
      return html;
    } catch {
      if (this.selectedNodeId !== nodeId) {
        return null;
      }
      this.configFieldsError = `No hay formulario de configuración para "${nodeType}".`;
      this.announce(this.configFieldsError);
      return null;
    }
  },

  resetConfig(): void {
    this.configSchema = null;
    this.configValues = {};
    this.configFieldErrors = {};
    this.configFieldsHtml = '';
    this.configFieldsError = '';
    this.expressionSources = {};
    this.expressionEnabled = {};
    this.expressionFallbacks = {};
  },

  nodeTrace(nodeId: string | null): NodeExecutionRead | null {
    if (nodeId === null) {
      return null;
    }
    return this.traces.find((item) => item.node_id === nodeId) ?? null;
  },

  // --- draft round trip ---------------------------------------------------
  async select(uid: string): Promise<void> {
    this.selectedUid = uid;
    this.selected = this.automations.find((item) => item.uid === uid) ?? null;
    this.issues = [];
    this.conflict = null;
    this.executions = [];
    this.traces = [];
    this.versions = [];
    this.versionPreview = null;
    this.rollbackPending = null;
    this.selectedNodeId = null;
    this.resetConfig();
    this.editor = { type: 'loading' };
    this.draft = null;
    if (uid === null) {
      return;
    }
    this.executionsLoading = true;
    let draft: AutomationDraftRead;
    // One round trip, not three. The versions and the execution log read only
    // `uid` (and the filters, which are already on the store), so neither waits
    // for the draft: they used to be awaited one after another behind it, and
    // opening a flow cost three serial latencies where one is enough. The
    // canvas still gets the draft first, because that is what it draws.
    //
    // Versions are fetched here for the *revision badge* only, and
    // `toggleVersions()` refetches them when the drawer opens, which is where
    // the whole list is actually read.
    const [draftResult, versionsResult, executionsResult] = await Promise.allSettled([
      requestJson<AutomationDraftRead>(`${API_ROOT}/${uid}/draft`),
      requestJson<AutomationVersionRead[]>(`${API_ROOT}/${uid}/versions`),
      this.fetchExecutions(uid),
    ]);
    if (draftResult.status === 'fulfilled') {
      this.versions = versionsResult.status === 'fulfilled' ? versionsResult.value : this.versions;
    }
    if (executionsResult.status === 'fulfilled') {
      this.executions = executionsResult.value.page;
      this.executionCursor = executionsResult.value.cursor;
    }
    this.executionsLoading = false;
    if (executionsResult.status === 'rejected') {
      // The canvas is the flow; a log that did not load is a stated failure, not
      // "this flow has never run", and `Actualizar` is in the executions header.
      this.notice = 'No se pudo cargar el historial de ejecuciones de este flujo.';
    }
    if (draftResult.status === 'rejected') {
      if (!isNotFound(draftResult.reason)) {
        this.fail(draftResult.reason);
        return;
      }
      // 404 means nothing saved yet: a brand new automation starts blank with
      // no extra code on the client.
      this.draft = { ...EMPTY_DRAFT };
      this.revision = 0;
      this.hydrate(emptyGraph());
      this.refreshIcons();
      return;
    }
    draft = draftResult.value;
    this.draft = draft;
    this.revision = draft.revision;
    const parsed = toNormalizedGraph(draft.definition);
    if (!parsed.ok) {
      this.issues = parsed.issues;
      this.hydrate(emptyGraph());
      this.announce('No se pudo leer el borrador guardado');
      return;
    }
    this.hydrate(parsed.graph, readViewport(draft.editor_state));
    this.refreshIcons();
  },

  /**
   * Puts a graph on the canvas without looking like a user edit.
   *
   * `Canvas.render` suppresses its own change events while hydrating, so
   * selecting a flow is not an autosave and cannot bump the revision.
   */
  hydrate(graph: NormalizedGraph, viewport: CanvasViewport = { x: 0, y: 0, zoom: 1 }): void {
    this.viewport = viewport;
    this.editor = { type: 'ready', graph };
    this.canvas?.clearNodeStates();
    this.canvas?.render(graph, viewport);
  },

  reloadDraft(): void {
    if (this.selectedUid !== null) {
      void this.select(this.selectedUid);
    }
  },

  // --- command bar --------------------------------------------------------
  async saveNow(): Promise<void> {
    await this.persist();
  },

  async rename(name: string): Promise<void> {
    const trimmed = name.trim();
    this.editingName = false;
    if (this.selectedUid === null || trimmed === '' || trimmed === this.selected?.name) {
      return;
    }
    try {
      this.selected = await requestJson<AutomationSummary>(
        `${API_ROOT}/${this.selectedUid}`,
        { method: 'PUT', body: JSON.stringify({ name: trimmed }) },
      );
      const index = this.automations.findIndex((item) => item.uid === this.selectedUid);
      if (index >= 0 && this.selected !== null) {
        this.automations.splice(index, 1, this.selected);
      }
      this.announce('Nombre actualizado');
    } catch (error) {
      this.fail(error);
    }
  },

  async publish(): Promise<void> {
    await this.run(`${API_ROOT}/${this.selectedUid ?? ''}/publish`, 'POST', 'Publicado');
  },

  async enableLive(): Promise<void> {
    await this.run(`${API_ROOT}/${this.selectedUid ?? ''}/enable`, 'POST', 'Live habilitado');
  },

  async disableLive(): Promise<void> {
    await this.run(`${API_ROOT}/${this.selectedUid ?? ''}/disable`, 'POST', 'Live deshabilitado');
  },

  // --- versions -----------------------------------------------------------
  async refreshVersions(): Promise<void> {
    const uid = this.selectedUid;
    if (uid === null) {
      return;
    }
    this.versions = await requestJson<AutomationVersionRead[]>(`${API_ROOT}/${uid}/versions`);
  },

  toggleVersions(): void {
    this.versionsOpen = !this.versionsOpen;
    if (this.versionsOpen) {
      void this.refreshVersions();
    }
  },

  closeVersions(): void {
    this.versionsOpen = false;
    this.versionPreview = null;
    this.rollbackPending = null;
  },

  /**
   * A change summary derived from the two `definition_json` payloads the API
   * already sends. No backend field is needed, and a wrong number here is
   * cosmetic where a missing one would be silent.
   */
  versionSummary(version: AutomationVersionRead): string {
    const index = this.versions.findIndex((item) => item.revision === version.revision);
    const older = index >= 0 ? this.versions[index + 1] : undefined;
    const here = graphCounts(version.definition_json);
    if (older === undefined) {
      return here.nodes === 0 ? 'Grafo vacío' : `${here.nodes} nodos · ${here.edges} aristas`;
    }
    const before = graphCounts(older.definition_json);
    const nodes = signed(here.nodes - before.nodes, 'nodo');
    const edges = signed(here.edges - before.edges, 'arista');
    if (nodes === '' && edges === '') {
      return 'Sin cambios en el grafo';
    }
    return [nodes, edges].filter((part) => part !== '').join(' · ');
  },

  /**
   * Renders a revision read-only on the canvas.
   *
   * `definition_json` comes with the version row, so a preview needs no second
   * request. Leaving the preview restores the draft, which is untouched.
   */
  previewVersion(revision: number): void {
    if (this.versionPreview === revision) {
      this.versionPreview = null;
      this.reloadDraft();
      return;
    }
    const version = this.versions.find((item) => item.revision === revision);
    if (version === undefined) {
      return;
    }
    const parsed = toNormalizedGraph(version.definition_json);
    if (!parsed.ok) {
      this.issues = parsed.issues;
      this.announce('Esa revisión no se puede leer');
      return;
    }
    this.versionPreview = revision;
    this.canvas?.clearNodeStates();
    this.canvas?.render(parsed.graph);
    this.announce(`Revisión ${revision} en vista previa`);
  },

  askRollback(revision: number): void {
    this.rollbackPending = revision;
  },

  cancelRollback(): void {
    this.rollbackPending = null;
  },

  /**
   * Loads a revision onto the canvas as the working draft, without publishing.
   *
   * The next autosave writes it as a new draft revision, so the old published
   * one stays published and rollback stays a separate, explicit decision.
   */
  restoreVersion(revision: number): void {
    const version = this.versions.find((item) => item.revision === revision);
    if (version === undefined) {
      return;
    }
    const parsed = toNormalizedGraph(version.definition_json);
    if (!parsed.ok) {
      this.issues = parsed.issues;
      this.announce('Esa revisión no se puede leer');
      return;
    }
    this.versionPreview = null;
    this.closeVersions();
    this.hydrate(parsed.graph);
    this.announce(`Revisión ${revision} restaurada como borrador. Guárdala y publícala.`);
  },

  /**
   * Rollback creates a new published revision from the selected one and the
   * backend disables live. The local draft survives until the request succeeds:
   * discarding it on a failure would throw away the user's work for nothing.
   */
  async confirmRollback(): Promise<void> {
    const revision = this.rollbackPending;
    const uid = this.selectedUid;
    if (revision === null || uid === null) {
      return;
    }
    this.rollbackBusy = true;
    try {
      this.selected = await requestJson<AutomationSummary>(`${API_ROOT}/${uid}/rollback`, {
        method: 'POST',
        body: JSON.stringify({ revision }),
      });
      this.rollbackPending = null;
      this.announce(`Reversión a la revisión ${revision} publicada. Live quedó deshabilitado.`);
      await this.select(uid);
    } catch (error) {
      this.fail(error);
    } finally {
      this.rollbackBusy = false;
    }
  },

  // --- autosave -----------------------------------------------------------
  /**
   * Debounced autosave, driven by the canvas events. Never publishes.
   *
   * `this.revision` is only adopted once a PUT resolves, so two overlapping
   * saves would send the same `expected_revision` and the loser would be
   * rejected with a 409 against its own edit. One save in flight, one queued
   * behind it, is the whole fix.
   */
  async persist(): Promise<void> {
    if (this.canvas === null || this.selectedUid === null) {
      return;
    }
    if (this.saveInFlight) {
      this.saveQueued = true;
      return;
    }
    const parsed = this.canvas.readGraph();
    if (!parsed.ok) {
      this.issues = parsed.issues;
      return;
    }
    this.viewport = this.canvas.viewport();
    const portIssues = validateGraphPorts(parsed.graph, this.validationPalette());
    if (portIssues.length > 0) {
      // The graph stays on the canvas: a validation problem must not cost the
      // user their work.
      this.issues = portIssues;
      this.editor = { type: 'error', message: 'validation_failed' };
      this.markInvalidNodes(portIssues);
      this.announce('Problema en el grafo: el borrador no se guardó');
      return;
    }
    if (parsed.graph.nodes.length > MAX_NODES_PER_GRAPH) {
      this.issues = [
        {
          path: 'nodes',
          code: 'graph_too_large',
          message: `un grafo admite como máximo ${MAX_NODES_PER_GRAPH} nodos`,
        },
      ];
      this.editor = { type: 'error', message: 'graph_too_large' };
      return;
    }
    this.issues = [];
    this.canvas?.markInvalid(new Set());
    this.editor = { type: 'saving', graph: parsed.graph };
    this.announce('Guardando borrador');
    this.saveInFlight = true;
    try {
      const saved = await requestJson<AutomationSummary>(`${API_ROOT}/${this.selectedUid}/draft`, {
        method: 'PUT',
        body: JSON.stringify({
          definition: serializeGraph(parsed.graph),
          editor_state: { viewport: this.viewport },
          expected_revision: this.revision,
        }),
      });
      this.selected = saved;
      // Adopt the revision we just wrote. Without this the next autosave sends
      // the revision we hydrated, which is stale the moment we created a draft,
      // and the guard would reject our own edit with a 409.
      this.revision = saved.draft_revision ?? this.revision;
      this.conflict = null;
      this.editor = { type: 'ready', graph: parsed.graph };
      this.announce('Borrador guardado');
    } catch (error) {
      this.onSaveError(error);
    } finally {
      this.saveInFlight = false;
      if (this.saveQueued) {
        this.saveQueued = false;
        void this.persist();
      }
    }
  },

  /** A network failure is retryable on the next change; a conflict is not. */
  onSaveError(error: unknown): void {
    if (error instanceof ApiError && error.code === 'draft_revision_conflict') {
      // The local graph is kept on purpose: discarding it would throw away the
      // user's work because someone else saved first.
      const conflict: DraftRevisionConflict = {
        code: 'draft_revision_conflict',
        current_revision: remoteRevision(error),
      };
      this.conflict = conflict;
      this.issues = [
        {
          path: 'revision',
          code: conflict.code,
          message: `la revisión remota es ${conflict.current_revision}; recarga para comparar`,
        },
      ];
      this.editor = { type: 'error', message: conflict.code };
      this.announce('Conflicto al guardar: el borrador cambió en otro sitio');
      return;
    }
    this.editor = { type: 'error', message: 'save_failed' };
    this.announce('Error al guardar: el grafo sigue aquí');
  },

  /** `issues[].path` is `nodes.<id>` or `edges[i]…`, so the node is recoverable. */
  markInvalidNodes(issues: GraphValidationIssue[]): void {
    const ids = new Set<string>();
    for (const issue of issues) {
      const match = /^nodes\.([^.[\]]+)/.exec(issue.path);
      if (match?.[1] !== undefined) {
        ids.add(match[1]);
      }
      const edge = /^edges\[(\d+)\]/.exec(issue.path);
      if (edge?.[1] !== undefined) {
        const endpoints = issueForEdge(this.graph, Number(edge[1]));
        if (endpoints !== null) {
          ids.add(endpoints);
        }
      }
    }
    this.canvas?.markInvalid(ids);
  },

  // --- execution area -----------------------------------------------------
  async runTest(): Promise<void> {
    const uid = this.selectedUid;
    if (uid === null) {
      return;
    }
    this.busy = true;
    try {
      const execution = await requestJson<AutomationExecutionRead>(`${API_ROOT}/${uid}/test`, {
        method: 'POST',
        body: JSON.stringify({ trigger_id: 'manual-ui', trigger_type: 'manual' }),
      });
      this.executions.unshift(execution);
      this.inspector.open = true;
      this.inspector.tab = 'debug';
      await this.pollExecution(execution.uid);
    } catch (error) {
      this.fail(error);
    } finally {
      this.busy = false;
    }
  },

  /**
   * Filters are server-side: the client chooses, the API filters. A visual
   * filter over the loaded page never replaces the API one.
   */
  /**
   * One page of the execution log, fetched but **not** applied.
   *
   * Returning the pair instead of writing the store is what lets `select()` run
   * this inside its `Promise.allSettled`: a page that lands after the user has
   * already picked another flow must not be written over the new one, so the
   * caller owns the write and a rejected page leaves the log untouched.
   */
  async fetchExecutions(
    uid: string,
    append = false,
  ): Promise<{ page: AutomationExecutionRead[]; cursor: number | null }> {
    const query = new URLSearchParams({ limit: String(EXECUTION_PAGE_SIZE) });
    for (const key of ['mode', 'status', 'error_type'] as const) {
      if (this.filters[key] !== '') {
        query.set(key, this.filters[key]);
      }
    }
    if (append && this.executionCursor !== null) {
      query.set('before_id', String(this.executionCursor));
    }
    const page = await requestJson<AutomationExecutionRead[]>(
      `${API_ROOT}/${uid}/executions?${query.toString()}`,
    );
    // Keyset is the cursor the server issued, so a same-second batch cannot
    // skip or repeat a row.
    return {
      page,
      cursor: page.length === EXECUTION_PAGE_SIZE ? lastCursor(page) : null,
    };
  },

  async loadExecutions(append = false): Promise<void> {
    const uid = this.selectedUid;
    if (uid === null) {
      return;
    }
    // Only the first page owns the loading state: `append` has rows already on
    // screen and must keep them.
    if (!append) {
      this.executionsLoading = true;
    }
    try {
      const { page, cursor } = await this.fetchExecutions(uid, append);
      this.executions = append ? [...this.executions, ...page] : page;
      this.executionCursor = cursor;
    } finally {
      this.executionsLoading = false;
    }
  },

  loadMoreExecutions(): void {
    void this.loadExecutions(true);
  },

  async openExecution(executionId: string): Promise<void> {
    const uid = this.selectedUid;
    if (uid === null) {
      return;
    }
    this.tracesRequest = executionId;
    this.tracesLoading = true;
    try {
      const traces = await requestJson<NodeExecutionRead[]>(
        `${API_ROOT}/${uid}/executions/${executionId}/nodes?limit=${TRACE_PAGE_SIZE}`,
      );
      // A newer row already asked for a different run. Writing this one would
      // paint the first execution's states on the canvas under the second
      // execution's name, and the four panels that read `traces` would answer
      // about a run the user did not open.
      if (this.tracesRequest !== executionId || this.selectedUid !== uid) {
        return;
      }
      this.traces = traces;
      this.paintRun();
      this.inspector.open = true;
      this.inspector.tab = 'debug';
    } catch (error) {
      // Not silent: a trace that did not load used to leave the previous run on
      // screen as if nothing had happened, which is the loading/failure
      // confusion this panel exists to avoid.
      //
      // `notice`, and not `fail()`: that one replaces `editor`, which is where
      // the graph lives, and a trace fetch that failed has nothing to say about
      // the canvas. It is only read here, so the parameter is not used.
      void error;
      if (this.tracesRequest === executionId) {
        this.notice = 'No se pudo cargar la traza de esa ejecución.';
        this.announce(this.notice);
      }
    } finally {
      if (this.tracesRequest === executionId) {
        this.tracesLoading = false;
      }
    }
  },

  /** A run paints the canvas: state per node, failures highlighted. */
  paintRun(): void {
    const states = new Map<string, NodeRunState>();
    for (const trace of this.traces) {
      states.set(trace.node_id, trace.status as NodeRunState);
    }
    this.canvas?.markRun(states);
  },

  clearRun(): void {
    this.traces = [];
    this.canvas?.clearNodeStates();
  },

  /**
   * Bounded polling while a run is in flight.
   *
   * Continuous polling would turn a stuck run into an endless request stream,
   * which is the failure mode this panel is meant to diagnose.
   */
  async pollExecution(executionId: string, attempt = 0): Promise<void> {
    const uid = this.selectedUid;
    if (uid === null || attempt > 10) {
      return;
    }
    await this.loadExecutions();
    const current = this.executions.find((item) => item.uid === executionId);
    if (current === undefined) {
      return;
    }
    if (current.status !== 'queued' && current.status !== 'running') {
      await this.openExecution(executionId);
      this.announce(`Ejecución ${STATUS_LABEL[current.status] ?? current.status}`);
      return;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 500 * (attempt + 1)));
    await this.pollExecution(executionId, attempt + 1);
  },

  async createAutomation(): Promise<void> {
    const name = `Automatización ${new Date().toISOString().slice(0, 16).replace('T', ' ')}`;
    const slug = name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '');
    this.busy = true;
    try {
      const created = await requestJson<AutomationSummary>(`${API_ROOT}/`, {
        method: 'POST',
        body: JSON.stringify({ name, slug }),
      });
      this.automations.unshift(created);
      await this.select(created.uid);
    } catch (error) {
      this.fail(error);
    } finally {
      this.busy = false;
    }
  },

  // --- envelope -----------------------------------------------------------
  /**
   * The envelope of the selected node, for the input and output views.
   *
   * It reads `selectedNodeId` and never `configNodeId`: the configuration view
   * can be closed while a node stays selected, and keying off the old id showed
   * an empty envelope for a node that was still selected.
   *
   * Empty is never shown as empty JSON. The template prints an explicit message
   * when there is no trace, because a blank panel is indistinguishable from a
   * panel that failed to load.
   */
  envelope(kind: 'input' | 'output'): { data: DataRecord[]; error: string | null } {
    const trace = this.nodeTrace(this.selectedNodeId);
    if (trace === null) {
      return { data: [], error: null };
    }
    return asEnvelope(kind === 'input' ? trace.input_json : trace.output_json);
  },

  /**
   * The node exposes an `error` port and nothing is wired to it.
   *
   * The backend treats exactly this as a failure, so the editor says so before
   * the run does: an error with nowhere to go is not a handled error, it is the
   * end of the branch.
   */
  errorPortUnwired(): boolean {
    const node = this.selectedNode;
    if (node === null || !node.ports.outputs.includes('error')) {
      return false;
    }
    return this.outgoingFor(node.id).filter((edge) => edge.port === 'error').length === 0;
  },

  /**
   * The safe message the last run produced, or an explicit "no error".
   *
   * `error_message` is what the backend redacted for display. It used to be
   * reachable only as one line inside the Output tab's JSON, which is the same
   * as not showing it.
   */
  lastErrorMessage(): string {
    const message = this.nodeTrace(this.selectedNodeId)?.error_message;
    return message === undefined || message === null || message === ''
      ? 'Ninguno en la última ejecución.'
      : message;
  },

  /**
   * Every output port, not just the one that carried data: a `decision` hides
   * the rule that did not fire otherwise.
   *
   * The winner comes from the run's own `selected_ports`, which is why this
   * works for a node that returned an error and no records: before, it had to
   * be read out of `data[].port`, and an errored node has no `data`.
   */
  outputPortsWithEdges(): { port: string; connected: number; winner: boolean }[] {
    const node = this.selectedNode;
    if (node === null) {
      return [];
    }
    const edges = this.outgoingFor(node.id);
    const winners = new Set(this.nodeTrace(this.selectedNodeId)?.selected_ports ?? []);
    return node.ports.outputs.map((port) => ({
      port,
      connected: edges.filter((edge) => edge.port === port).length,
      winner: winners.has(port),
    }));
  },

  // --- internals ----------------------------------------------------------
  validationPalette() {
    return [...this.palette, ...this.triggers.map(triggerAsNodeMetadata)];
  },

  /** `true` when the request succeeded, so callers can branch on it. */
  async run(url: string, method: string, message: string, body?: unknown): Promise<boolean> {
    this.busy = true;
    try {
      this.selected = await requestJson<AutomationSummary>(url, {
        method,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      this.announce(message);
      if (url.endsWith('/publish')) {
        await this.refreshVersions();
      }
      return true;
    } catch (error) {
      this.fail(error);
      return false;
    } finally {
      this.busy = false;
    }
  },

  fail(error: unknown): void {
    const message = error instanceof Error ? error.message : 'request_failed';
    this.editor = { type: 'error', message };
    this.announce(message);
  },

  announce(message: string): void {
    this.announcement = message;
  },

  /**
   * Replaces `<i data-lucide>` with real SVGs.
   *
   * `layouts/panel.html` calls `lucide.createIcons()` on `DOMContentLoaded` and
   * on `htmx:afterSettle`. Neither fires for markup Alpine injects, so every icon
   * inside an `x-for` stayed an invisible placeholder. The two moments icons
   * appear are a load and a flow switch, so those are the two that ask again.
   * Calling it twice is safe: converted nodes are no longer `[data-lucide]`.
   */
  refreshIcons(): void {
    const lucide = (window as unknown as { lucide?: { createIcons(): void } }).lucide;
    lucide?.createIcons();
  },
};

function emptyGraph(): NormalizedGraph {
  return { schema_version: 1, nodes: [], edges: [] };
}

/** Narrows a persisted envelope. `error` is always present, never `undefined`. */
function asEnvelope(value: DataRecord): { data: DataRecord[]; error: string | null } {
  const data = value.data;
  const error = value.error;
  return {
    data: Array.isArray(data) ? data.filter(isRecord) : [],
    error: typeof error === 'string' ? error : null,
  };
}

function isRecord(value: JsonValue): value is DataRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** `undefined` means "no parseó", which es lo que el editor necesita distinguir. */
function tryParseJson(raw: string): JsonValue | undefined {
  try {
    return JSON.parse(raw) as JsonValue;
  } catch {
    return undefined;
  }
}

function matches(label: string, type: string, category: string, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (needle === '') {
    return true;
  }
  return `${label} ${type} ${category}`.toLowerCase().includes(needle);
}

function graphCounts(definition: DataRecord): { nodes: number; edges: number } {
  return {
    nodes: Array.isArray(definition.nodes) ? definition.nodes.length : 0,
    edges: Array.isArray(definition.edges) ? definition.edges.length : 0,
  };
}

function signed(delta: number, noun: string): string {
  if (delta === 0) {
    return '';
  }
  const value = Math.abs(delta);
  const plural = `${value} ${noun}${value === 1 ? '' : 's'}`;
  return delta > 0 ? `+${plural}` : `-${plural}`;
}

/** An issue on `edges[i]` belongs to the node at that index's source. */
function issueForEdge(graph: NormalizedGraph | null, index: number): string | null {
  return graph?.edges[index]?.source ?? null;
}

/** The keyset cursor is the token the server issued, not a guessed id. */
function lastCursor(page: AutomationExecutionRead[]): number | null {
  return page.length === 0 ? null : (page[page.length - 1]?.cursor_id ?? null);
}

function readViewport(editorState: DataRecord): CanvasViewport {
  const viewport = editorState.viewport;
  if (typeof viewport !== 'object' || viewport === null || Array.isArray(viewport)) {
    return { x: 0, y: 0, zoom: 1 };
  }
  const record = viewport as Record<string, JsonValue>;
  return {
    x: typeof record.x === 'number' ? record.x : 0,
    y: typeof record.y === 'number' ? record.y : 0,
    zoom: typeof record.zoom === 'number' ? record.zoom : 1,
  };
}

function groupByCategory(
  palette: NodeTypeMetadata[],
): { category: string; items: NodeTypeMetadata[] }[] {
  const groups = new Map<string, NodeTypeMetadata[]>();
  for (const item of [...palette].sort((left, right) => left.type.localeCompare(right.type))) {
    const bucket = groups.get(item.category) ?? [];
    bucket.push(item);
    groups.set(item.category, bucket);
  }
  return [...groups.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([category, items]) => ({ category, items }));
}

/** Client-side schema check for immediate feedback; the backend revalidates. */
function validateAgainstSchema(
  schema: Record<string, unknown> | null,
  values: Record<string, JsonValue>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (schema === null) {
    return errors;
  }
  const required = Array.isArray(schema.required) ? schema.required : [];
  for (const key of required) {
    if (typeof key !== 'string') {
      continue;
    }
    const value = values[key];
    if (value === undefined || value === null || value === '') {
      errors[key] = 'obligatorio';
    }
  }
  return errors;
}

/** The server-rendered form fragment for a node type: the registry schema is the authority. */
function remoteRevision(error: ApiError): number {
  return Number(error.message.match(/revision (\d+)/)?.[1] ?? 0);
}

function configPartialUrl(nodeType: string): string {
  return `${CONFIG_PARTIALS}/${encodeURIComponent(nodeType)}/config`;
}

// The page enqueues this bundle before `index.js`, which is what calls
// `Alpine.start()`. That way the listener is registered before `alpine:init`.
document.addEventListener('alpine:init', () => {
  window.Alpine.data('automationsEditor', () => store);
});

export { store };

interface ExpressionValue {
  [key: string]: JsonValue;
  $expression: string;
}

function isExpressionValue(value: JsonValue | undefined): value is ExpressionValue {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return false;
  }
  const candidate = value as Record<string, JsonValue>;
  return Object.keys(candidate).length === 1 && typeof candidate.$expression === 'string';
}

function collectExpressionPaths(
  value: DataRecord,
  prefix: string,
  paths: Set<string>,
  depth: number,
): void {
  if (depth > 4) {
    return;
  }
  for (const [key, item] of Object.entries(value)) {
    const path = prefix === '' ? key : `${prefix}.${key}`;
    paths.add(path);
    if (isRecord(item)) {
      collectExpressionPaths(item, path, paths, depth + 1);
    }
  }
}
