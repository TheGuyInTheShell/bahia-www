/**
 * Adapter between the canvas library's permissive shape and the normalized DTO.
 *
 * The library hands us `unknown`: it is narrowed here with type guards and
 * returned as a discriminated result. Nothing is ever cast. The two directions
 * are asymmetric on purpose — see the port mapping in `contracts/canvas.md`:
 *
 *   canvas `edges[].sourceAnchorId` <-> DTO `edges[].source_port`
 *
 * A named anchor *is* a port, so the mapping is one to one and the registry
 * metadata stays the single source of truth for port validation.
 */

import type LogicFlow from '@logicflow/core';

import type {
  DataRecord,
  GraphEdge,
  GraphNode,
  GraphParseResult,
  GraphValidationIssue,
  JsonValue,
  NormalizedGraph,
} from '../types';

export const SCHEMA_VERSION = 1;

/** Registry defaults for a type that does not declare ports explicitly. */
const DEFAULT_SOURCE_PORT = 'output';
const DEFAULT_TARGET_PORT = 'input';

type UnknownRecord = Record<string, unknown>;

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readString(value: unknown): string | null {
  return typeof value === 'string' && value.length > 0 ? value : null;
}

function readNumber(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function readVersion(value: unknown): number {
  return typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : 1;
}

function toConfig(value: unknown): Record<string, JsonValue> {
  if (!isRecord(value)) {
    return {};
  }
  const entries = Object.entries(value).filter(
    (entry): entry is [string, JsonValue] => entry[1] !== undefined,
  );
  return Object.fromEntries(entries);
}

function parseNode(raw: unknown, index: number, issues: GraphValidationIssue[]): GraphNode | null {
  if (!isRecord(raw)) {
    issues.push({ path: `nodes[${index}]`, code: 'node_invalid', message: 'node must be an object' });
    return null;
  }
  const id = readString(raw.id);
  const type = readString(raw.type);
  if (id === null || type === null) {
    issues.push({
      path: `nodes[${index}]`,
      code: 'node_invalid',
      message: 'node requires non-empty id and type',
    });
    return null;
  }
  // The canvas nests the domain fields under `properties`; the normalized DTO
  // keeps them at the top level. Accepting both is what makes the round trip
  // in `contracts/canvas.md` invariant 6 hold.
  const properties = isRecord(raw.properties) ? raw.properties : {};
  const config = isRecord(properties.config) ? properties.config : isRecord(raw.config) ? raw.config : null;
  return {
    id,
    type,
    version: readVersion(properties.version ?? raw.version),
    x: readNumber(properties.x ?? raw.x, 0),
    y: readNumber(properties.y ?? raw.y, 0),
    config: toConfig(config),
    is_trigger: (properties.is_trigger ?? raw.is_trigger) === true,
  };
}

interface RawEdge {
  source: string;
  target: string;
  sourcePort: string;
  targetPort: string;
}

function parseEdge(raw: unknown, index: number, issues: GraphValidationIssue[]): RawEdge | null {
  if (!isRecord(raw)) {
    issues.push({
      path: `edges[${index}]`,
      code: 'connection_invalid',
      message: 'edge must be an object',
    });
    return null;
  }
  const source = readString(raw.source) ?? readString(raw.sourceNodeId);
  const target = readString(raw.target) ?? readString(raw.targetNodeId);
  if (source === null || target === null) {
    issues.push({
      path: `edges[${index}]`,
      code: 'connection_invalid',
      message: 'edge requires non-empty source and target',
    });
    return null;
  }
  return {
    source,
    target,
    sourcePort:
      readString(raw.sourceAnchorId) ??
      readString(raw.source_port) ??
      DEFAULT_SOURCE_PORT,
    targetPort:
      readString(raw.targetAnchorId) ??
      readString(raw.target_port) ??
      DEFAULT_TARGET_PORT,
  };
}

function toEdge(edge: RawEdge): GraphEdge {
  return {
    source: edge.source,
    target: edge.target,
    source_port: edge.sourcePort,
    target_port: edge.targetPort,
  };
}

type PortRules = { input: string[]; output: string[]; dynamicIn: boolean; dynamicOut: boolean };

function collectUnknownPorts(
  graph: NormalizedGraph,
  metadata: Map<string, PortRules>,
  issues: GraphValidationIssue[],
): void {
  const known = new Set(graph.nodes.map((node) => node.id));
  for (const [index, edge] of graph.edges.entries()) {
    if (!known.has(edge.source) || !known.has(edge.target)) {
      issues.push({
        path: `edges[${index}]`,
        code: 'edge_endpoint_unknown',
        message: `connection references unknown node: ${edge.source} -> ${edge.target}`,
      });
      continue;
    }
    const sourceMeta = metadata.get(edge.source);
    const targetMeta = metadata.get(edge.target);
    if (sourceMeta && !sourceMeta.dynamicOut && !sourceMeta.output.includes(edge.source_port)) {
      issues.push({
        path: `edges[${index}].source_port`,
        code: 'port_unknown',
        message: `unknown output port: ${edge.source_port}`,
      });
    }
    if (targetMeta && !targetMeta.dynamicIn && !targetMeta.input.includes(edge.target_port)) {
      issues.push({
        path: `edges[${index}].target_port`,
        code: 'port_unknown',
        message: `unknown input port: ${edge.target_port}`,
      });
    }
  }
}

interface NodeTypeMetadataLike {
  type: string;
  input_ports: string[];
  output_ports: string[];
  dynamic_input_ports: boolean;
  dynamic_output_ports: boolean;
}

/** Narrows the canvas shape to the normalized DTO, in both directions of the flow. */
export function toNormalizedGraph(raw: unknown): GraphParseResult {
  const issues: GraphValidationIssue[] = [];
  if (!isRecord(raw)) {
    return {
      ok: false,
      issues: [{ path: 'root', code: 'graph_invalid', message: 'graph must be an object' }],
    };
  }

  // The saved definition always carries the version; a mismatch is corruption,
  // not a value to coerce, so it is surfaced instead of silently normalized.
  if (raw.schema_version !== undefined && raw.schema_version !== SCHEMA_VERSION) {
    return {
      ok: false,
      issues: [
        {
          path: 'schema_version',
          code: 'version_not_supported',
          message: `unsupported graph schema version: ${String(raw.schema_version)}`,
        },
      ],
    };
  }

  const rawNodes = Array.isArray(raw.nodes) ? raw.nodes : [];
  const nodes = rawNodes
    .map((node, index) => parseNode(node, index, issues))
    .filter((node): node is GraphNode => node !== null);

  const rawEdges = Array.isArray(raw.edges) ? raw.edges : [];
  const edges = rawEdges
    .map((edge, index) => parseEdge(edge, index, issues))
    .filter((edge): edge is RawEdge => edge !== null)
    .map((edge) => toEdge(edge));

  const seen = new Set<string>();
  for (const node of nodes) {
    if (seen.has(node.id)) {
      issues.push({ path: `nodes.${node.id}`, code: 'node_duplicate', message: `duplicate node id: ${node.id}` });
    }
    seen.add(node.id);
  }

  const graph: NormalizedGraph = {
    schema_version: SCHEMA_VERSION,
    nodes,
    edges,
  };

  if (issues.length > 0) {
    return { ok: false, issues };
  }
  return { ok: true, graph };
}

/** Validates ports and endpoints against the registry metadata. */
export function validateGraphPorts(
  graph: NormalizedGraph,
  palette: NodeTypeMetadataLike[],
): GraphValidationIssue[] {
  const metadata = new Map(
    palette.map((item) => [
      item.type,
      {
        input: item.input_ports,
        output: item.output_ports,
        dynamicIn: item.dynamic_input_ports,
        dynamicOut: item.dynamic_output_ports,
      },
    ]),
  );
  const issues: GraphValidationIssue[] = [];

  for (const node of graph.nodes) {
    if (!metadata.has(node.type)) {
      issues.push({
        path: `nodes.${node.id}`,
        code: 'node_unknown',
        message: `unknown node type: ${node.type}`,
      });
    }
  }

  collectUnknownPorts(graph, byNodeId(graph, metadata), issues);
  return issues;
}

/** Port rules are declared per type but looked up per node, so both keys are needed. */
function byNodeId(graph: NormalizedGraph, byType: Map<string, PortRules>): Map<string, PortRules> {
  const result = new Map<string, PortRules>();
  for (const node of graph.nodes) {
    const rules = byType.get(node.type);
    if (rules) {
      result.set(node.id, rules);
    }
  }
  return result;
}

/** Triggers are nodes without input ports; they are validated as such. */
export function triggerAsNodeMetadata(trigger: { type: string }): NodeTypeMetadataLike {
  return {
    type: trigger.type,
    input_ports: [],
    output_ports: [DEFAULT_SOURCE_PORT],
    dynamic_input_ports: false,
    dynamic_output_ports: false,
  };
}

let edgeSequence = 0;

/**
 * What the canvas needs to draw a node that the normalized DTO does not carry.
 *
 * Label, size and category are presentation, so they are resolved by the caller
 * — the canvas knows the registry, the adapter does not. None of it round-trips:
 * `toNormalizedGraph` ignores it, which is what keeps the invariant in
 * `contracts/canvas.md` intact.
 */
export interface NodeRenderHint {
  text: string;
  width: number;
  height: number;
  category: string;
  /** The lucide name the type declares. Empty falls back to the category. */
  icon: string;
}

const DEFAULT_HINT: NodeRenderHint = {
  text: '',
  width: 184,
  height: 64,
  category: 'flow',
  icon: '',
};

/**
 * The library's own default edge type (`GraphModel`: `options.edgeType || 'polyline'`).
 *
 * It has to be written on the wire data, not left implicit. With `type` missing,
 * `graphDataToModel` still resolves the model class from the default — so
 * `readGraph()` reports the edge as saved — but `Graph.getComponent` looks the
 * *view* up by `model.type`, gets `undefined`, and renders nothing. The edge
 * exists in the model and nowhere else: it never appears on the canvas and
 * nothing reports an error.
 *
 * Exported because the canvas registers its view under the same name; two
 * spellings of one edge type is how an edge ends up with a model and no view.
 */
export const WORKFLOW_EDGE_TYPE = 'polyline';

/** Normalized DTO -> canvas render data. Positions stay on the node, not in `properties`. */
export function fromNormalizedGraph(
  graph: NormalizedGraph,
  hint?: (node: GraphNode) => NodeRenderHint,
): LogicFlow.GraphConfigData {
  return {
    nodes: graph.nodes.map((node) => {
      const described = { ...DEFAULT_HINT, ...(hint?.(node) ?? {}) };
      return {
        id: node.id,
        type: node.type,
        x: node.x,
        y: node.y,
        text: described.text || node.type,
        // The size travels in `properties`: `pickNodeConfig` drops a top-level
        // `width`/`height`, so only this survives `lf.render()`. See
        // `Canvas.portNodeClass.setAttributes`.
        properties: {
          config: node.config,
          category: described.category,
          icon: described.icon,
          is_trigger: node.is_trigger,
          version: node.version,
          x: node.x,
          y: node.y,
          width: described.width,
          height: described.height,
        },
      };
    }),
    edges: graph.edges.map((edge) => {
      edgeSequence += 1;
      return {
        id: `edge_${edgeSequence}`,
        type: WORKFLOW_EDGE_TYPE,
        sourceNodeId: edge.source,
        sourceAnchorId: edge.source_port,
        targetNodeId: edge.target,
        targetAnchorId: edge.target_port,
      };
    }),
  };
}

/** Canvas data -> normalized DTO. This is what the autosave sends. */
export function serializeGraph(graph: NormalizedGraph): DataRecord {
  return {
    schema_version: graph.schema_version,
    nodes: graph.nodes.map((node) => ({
      id: node.id,
      type: node.type,
      version: node.version,
      x: node.x,
      y: node.y,
      config: node.config,
      is_trigger: node.is_trigger,
    })),
    edges: graph.edges.map((edge) => ({
      source: edge.source,
      target: edge.target,
      source_port: edge.source_port,
      target_port: edge.target_port,
    })),
  };
}
