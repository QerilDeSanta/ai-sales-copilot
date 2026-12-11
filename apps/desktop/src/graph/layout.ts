/**
 * Dagre layout -- runs ONLY when the graph JSON changes (load / script update).
 * Never called on transcript.append: layout results are memo-injected into
 * ScriptGraph via a layout-key equality check.
 */
import dagre from "dagre";
import type { GraphSpec } from "../store/copilotStore";

export interface PositionedNode {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface LayoutResult {
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
}

const NODE_W = 210;
const NODE_H = 64;

export function layoutGraph(spec: GraphSpec): LayoutResult {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "LR", nodesep: 36, ranksep: 70, marginx: 24, marginy: 24 });
  g.setDefaultEdgeLabel(() => ({}));

  for (const n of spec.nodes) g.setNode(n.id, { width: NODE_W, height: NODE_H });
  for (const e of spec.edges) g.setEdge(e.from, e.to);

  dagre.layout(g);

  const positions = new Map<string, { x: number; y: number }>();
  for (const n of spec.nodes) {
    const pos = g.node(n.id) as { x: number; y: number };
    positions.set(n.id, { x: pos.x - NODE_W / 2, y: pos.y - NODE_H / 2 });
  }
  const out = g.graph() as { width?: number; height?: number };
  return { positions, width: out.width ?? 800, height: out.height ?? 400 };
}

/** Stable cache key for a graph spec (deep JSON identity). */
export function layoutKeyOf(spec: GraphSpec): string {
  return JSON.stringify([spec.nodes, spec.edges]);
}
