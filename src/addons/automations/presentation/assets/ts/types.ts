/**
 * TypeScript contracts for the automations addon.
 *
 * They mirror the JSON the backend produces (`runtime/palette.py` and
 * `runtime/graph.py`). No domain payload uses `any`; `unknown` is narrowed by
 * type guards at the boundary.
 */

export type ErrorType = 'trigger' | 'node' | 'code';

export type ExecutionMode = 'test' | 'live';

export type ExecutionStatus =
  | 'queued'
  | 'running'
  | 'waiting'
  | 'retrying'
  | 'completed'
  | 'completed_with_errors'
  | 'failed'
  | 'cancelled';

export type TriggerType = 'manual' | 'chat' | 'cron' | 'webhook';

export type JsonPrimitive = string | number | boolean | null;

export type JsonValue = JsonPrimitive | JsonValue[] | { [key: string]: JsonValue };

export type DataRecord = Record<string, JsonValue>;

export interface NodeEnvelope {
  data: DataRecord[];
  error: string | null;
}

export interface NodeCapabilities {
  test: boolean;
  live: boolean;
}

export interface NodeTypeMetadata {
  type: string;
  version: number;
  label: string;
  /** One line for the palette, declared by the node's own class. */
  description: string;
  category: string;
  /** The lucide name the type declares. The canvas and the HTML both use it. */
  icon: string;
  input_ports: string[];
  output_ports: string[];
  dynamic_input_ports: boolean;
  dynamic_output_ports: boolean;
  allow_error_output: boolean;
  configuration_schema: Record<string, unknown> | null;
  capabilities: NodeCapabilities;
}

export interface TriggerTypeMetadata {
  type: string;
  version: number;
  label: string;
  description: string;
  icon: string;
  configuration_schema: Record<string, unknown> | null;
}

export interface GraphNode {
  id: string;
  type: string;
  version: number;
  /** Canvas position. Visual state, but part of the saved definition. */
  x: number;
  y: number;
  config: Record<string, JsonValue>;
  is_trigger: boolean;
}

export interface GraphEdge {
  source: string;
  target: string;
  source_port: string;
  target_port: string;
}

export interface NormalizedGraph {
  schema_version: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface GraphValidationIssue {
  path: string;
  code: string;
  message: string;
}

export type GraphParseResult =
  | { ok: true; graph: NormalizedGraph }
  | { ok: false; issues: GraphValidationIssue[] };

export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}

export interface AutomationSummary {
  uid: string;
  name: string;
  slug: string;
  status: string;
  is_live_enabled: boolean;
  /**
   * Draft revision, populated only by the draft-save response. The list and
   * read endpoints return `null`: the revision lives on the version row.
   */
  draft_revision: number | null;
}

export interface AutomationDraftRead {
  definition: DataRecord;
  editor_state: DataRecord;
  revision: number;
}

export interface SaveDraftRequest {
  definition: DataRecord;
  editor_state: DataRecord;
  expected_revision: number;
}

export interface DraftRevisionConflict {
  code: 'draft_revision_conflict';
  current_revision: number;
}

/**
 * A version row. It mirrors `domain/schemas.py::AutomationVersionRead` exactly,
 * including `definition_json`: the Versions panel previews a revision by
 * rendering that graph read-only, which is why no extra endpoint is needed.
 */
export interface AutomationVersionRead {
  uid: string;
  automation_id: number;
  revision: number;
  state: 'draft' | 'published' | 'archived';
  definition_json: DataRecord;
  editor_state_json: DataRecord;
  checksum: string;
  /** A user id, not a name: the API does not join the author. */
  created_by: number;
  created_at: string;
  updated_at: string;
  published_at: string | null;
}

export interface AutomationExecutionRead {
  uid: string;
  /** Opaque keyset token for server-side pagination. */
  cursor_id: number | null;
  mode: ExecutionMode;
  trigger_id: string;
  trigger_type: TriggerType;
  event_id: string | null;
  dedupe_key: string | null;
  status: ExecutionStatus;
  error_type: ErrorType | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface NodeExecutionRead {
  uid: string;
  execution_id: number;
  node_id: string;
  node_type: string;
  status: string;
  attempt: number;
  input_json: DataRecord;
  output_json: DataRecord;
  /**
   * The ports this node actually selected on that run.
   *
   * Not derivable from `output_json`: a `decision` that picked one of three
   * rules returns the same records as the two it skipped, and a node that
   * failed returns none at all.
   */
  selected_ports: string[];
  error_type: ErrorType | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
}

/**
 * Editor lifecycle. A discriminated union so every transition is exhaustive:
 * `loading` cannot be forgotten, and `saving` can never be confused with `dirty`.
 */
export type EditorState =
  | { type: 'loading' }
  | { type: 'ready'; graph: NormalizedGraph }
  | { type: 'dirty'; graph: NormalizedGraph }
  | { type: 'saving'; graph: NormalizedGraph }
  | { type: 'error'; message: string };

export const SAVE_BADGE: Record<EditorState['type'], string> = {
  loading: 'Loading',
  ready: 'Saved',
  dirty: 'Unsaved changes',
  saving: 'Saving',
  error: 'Save failed',
};

export type DrawerKind = 'input' | 'output' | 'debug';

/**
 * The inspector's five views. `config` is the default: selecting a node
 * configures it in place, it does not open a blocking modal.
 */
export type InspectorTab = 'config' | 'input' | 'output' | 'errors' | 'debug';

export const INSPECTOR_TABS: readonly InspectorTab[] = [
  'config',
  'input',
  'output',
  'errors',
  'debug',
] as const;

/** Per-node run state, from `domain/types.py::NodeStatus`. Drives the node CSS state. */
export type NodeRunState =
  | 'pending'
  | 'running'
  | 'waiting'
  | 'retrying'
  | 'completed'
  | 'completed_with_errors'
  | 'failed'
  | 'skipped';
